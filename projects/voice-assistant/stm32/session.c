#include "wire.h"
#include "mbedtls/sha1.h"
#include "mbedtls/base64.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <ctype.h>

static bool online, pong_pending;
static char server_session_id[96];
static uint32_t ping_token, ping_sent, last_poll, last_audio_activity, last_event;
static const unsigned heartbeat_grace_ms = 40000, pong_timeout_ms = 20000;

void ws_pong(const uint8_t *data, unsigned len) {
    if (pong_pending && len == sizeof ping_token &&
        !memcmp(data, &ping_token, sizeof ping_token)) {
        pong_pending = false;
        log_line("WS PONG");
    }
}

/* 24 kHz model PCM -> 8 kHz mono WAV. Keep a partial group across delta events. */
typedef struct {
    int fd;
    uint8_t six[6], out[1024];
    unsigned tail, used, total;
} Reply;
static Reply reply;
static bool expecting_audio;
static bool fixture;
static uint32_t upload_start;
static void latency(const char *stage) {
    char line[64];
    snprintf(line, sizeof line, "%s %lu ms", stage, (unsigned long)(now_ms() - upload_start));
    log_line(line);
}
static bool flush_pcm(void) {
    if (reply.used && !file_write(reply.fd, reply.out, reply.used))
        return false;
    reply.used = 0;
    return true;
}
static bool pcm_byte(uint8_t c) {
    if (!reply.total && !reply.tail)
        latency("FIRST CLOUD PCM");
    reply.six[reply.tail++] = c;
    if (reply.tail == 6) {
        int sum = 0;
        for (unsigned i = 0; i < 6; i += 2)
            sum += (int16_t)(reply.six[i] | (reply.six[i + 1] << 8));
        uint16_t v = (uint16_t)(int16_t)(sum / 3);
        reply.out[reply.used++] = v;
        reply.out[reply.used++] = v >> 8;
        reply.tail = 0;
        reply.total += 2;
        if (reply.total > 480000 || (reply.used == sizeof reply.out && !flush_pcm()))
            return false;
    }
    return true;
}
typedef struct {
    uint8_t quad[4];
    unsigned n;
    bool padded;
} B64;
static bool decode_char(B64 *d, int c) {
    if (d->padded)
        return false;
    d->quad[d->n++] = (uint8_t)c;
    if (d->n == 4) {
        uint8_t result[3];
        size_t n = 0;
        if (mbedtls_base64_decode(result, sizeof result, &n, d->quad, 4) || !n)
            return false;
        for (unsigned i = 0; i < n; i++)
            if (!pcm_byte(result[i]))
                return false;
        d->padded = n != 3;
        d->n = 0;
    }
    return true;
}
typedef struct {
    Message msg;
    int c;
    char type[72], result[24], reason[64], session_id[96], fixture_text[120];
    bool reports_modalities, includes_audio;
    int spool;
    unsigned saved, used;
    uint8_t chunk[512];
} Event;
/* JSON fields may arrive in either order. Keep an untyped delta on the MCU
   until its event type is known; spill only the excess to the modem. */
static uint8_t pending_delta[32768];
static void advance(Event *e) { e->c = message_byte(&e->msg, true); }
static void spaces(Event *e) {
    while (e->c >= 0 && e->c <= 32)
        advance(e);
}
static bool string(Event *e, char *out, unsigned cap) {
    if (e->c != '"')
        return false;
    unsigned n = 0;
    advance(e);
    while (e->c != '"') {
        if (e->c < 32)
            return false;
        if (e->c == '\\') {
            advance(e);
            if (e->c < 0)
                return false;
        }
        if (out && n + 1 < cap)
            out[n++] = (char)e->c;
        advance(e);
    }
    if (out)
        out[n] = 0;
    advance(e);
    return true;
}
static bool spool_flush(Event *e) {
    if (e->used && !file_write(e->spool, e->chunk, e->used))
        return false;
    e->used = 0;
    return true;
}
static bool delta(Event *e) {
    if (!expecting_audio)
        return string(e, NULL, 0);
    bool audio = !strcmp(e->type, "response.audio.delta");
    if (!audio && e->type[0])
        return string(e, NULL, 0);
    if (e->c != '"')
        return false;
    B64 d = {0};
    advance(e);
    while (e->c != '"') {
        if (e->c < 32)
            return false;
        if (e->c == '\\') {
            advance(e);
            if (e->c < 0)
                return false;
        }
        if (audio) {
            if (!decode_char(&d, e->c))
                return false;
        } else if (e->saved < sizeof pending_delta) {
            pending_delta[e->saved++] = e->c;
        } else {
            if (e->spool < 0) {
                e->spool = file_open("UFS:va_delta.tmp", 1);
                if (e->spool < 0)
                    return false;
            }
            e->chunk[e->used++] = e->c;
            e->saved++;
            if (e->used == sizeof e->chunk && !spool_flush(e))
                return false;
        }
        advance(e);
    }
    advance(e);
    return !d.n && (audio || spool_flush(e));
}
enum object_kind { OTHER, RESPONSE, SESSION, MODALITIES };
static bool value(Event *e, unsigned depth, enum object_kind kind) {
    if (depth > 24)
        return false;
    spaces(e);
    if (e->c == '"')
        return string(e, NULL, 0);
    if (e->c == '{' || e->c == '[') {
        bool obj = e->c == '{';
        int end = obj ? '}' : ']';
        advance(e);
        spaces(e);
        while (e->c != end) {
            char field[48] = "";
            if (obj) {
                if (!string(e, field, sizeof field))
                    return false;
                spaces(e);
                if (e->c != ':')
                    return false;
                advance(e);
                spaces(e);
            }
            bool ok;
            if (depth == 0 && !strcmp(field, "type"))
                ok = string(e, e->type, sizeof e->type);
            else if (depth == 0 && !strcmp(field, "delta"))
                ok = delta(e);
            else if (fixture && (!strcmp(field, "transcript") || !strcmp(field, "text")) && e->c == '"')
                ok = string(e, e->fixture_text, sizeof e->fixture_text);
            else if (kind == RESPONSE && !strcmp(field, "status"))
                ok = string(e, e->result, sizeof e->result);
            else if (kind == SESSION && !strcmp(field, "id"))
                ok = string(e, e->session_id, sizeof e->session_id);
            else if (kind == MODALITIES && e->c == '"') {
                char modality[24];
                ok = string(e, modality, sizeof modality);
                e->reports_modalities = true;
                e->includes_audio |= !strcmp(modality, "audio");
            } else if (depth >= 2 && (!strcmp(field, "reason") || !strcmp(field, "code")) &&
                       e->c == '"')
                ok = string(e, e->reason, sizeof e->reason);
            else {
                enum object_kind child = OTHER;
                if (depth == 0 && !strcmp(field, "response"))
                    child = RESPONSE;
                if (depth == 0 && !strcmp(field, "session"))
                    child = SESSION;
                if (kind == SESSION && !strcmp(field, "modalities"))
                    child = MODALITIES;
                ok = value(e, depth + 1, child);
            }
            if (!ok)
                return false;
            spaces(e);
            if (e->c == end)
                break;
            if (e->c != ',')
                return false;
            advance(e);
            spaces(e);
        }
        advance(e);
        return true;
    }
    if (e->c < 0 || !(e->c == '-' || isdigit(e->c) || e->c == 't' || e->c == 'f' || e->c == 'n'))
        return false;
    do {
        advance(e);
    } while (e->c > 32 && e->c != ',' && e->c != ']' && e->c != '}');
    return true;
}
static bool read_event(Event *e) {
    memset(e, 0, sizeof *e);
    e->spool = -1;
    advance(e);
    if (e->c == CONTROL_FRAME)
        return true;
    bool ok = value(e, 0, OTHER);
    spaces(e);
    ok = ok && e->c == END_MESSAGE && e->type[0] && strcmp(e->type, "error");
    if (ok && e->saved && !strcmp(e->type, "response.audio.delta")) {
        B64 d = {0};
        unsigned cached = e->saved < sizeof pending_delta ? e->saved : sizeof pending_delta;
        for (unsigned i = 0; ok && i < cached; i++)
            ok = decode_char(&d, pending_delta[i]);
        e->saved -= cached;
        if (ok && e->spool >= 0)
            ok = file_seek_start(e->spool);
        while (ok && e->saved) {
            unsigned n = e->saved > sizeof e->chunk ? sizeof e->chunk : e->saved;
            ok = file_read(e->spool, e->chunk, n) == (int)n;
            for (unsigned i = 0; ok && i < n; i++)
                ok = decode_char(&d, e->chunk[i]);
            e->saved -= n;
        }
        ok = ok && !d.n;
    }
    if (e->spool >= 0) {
        file_close(e->spool);
        at_ok("AT+QFDEL=\"UFS:va_delta.tmp\"", 1500);
    }
    if (ok) {
        last_event = now_ms();
        if (!strcmp(e->type, "heartbeat"))
            log_line("GLM HEARTBEAT");
    }
    return ok;
}
bool ws_is_open(void) { return online; }
static Message idle_message;
static char idle_json[2048];
static unsigned idle_length;

static bool idle_event(void) {
    if (idle_length >= sizeof idle_json)
        return true; /* An unrequested audio delta can be much larger than SRAM. */
    idle_json[idle_length] = 0;
    char type[72];
    if (json_field(idle_json, NULL, "type", type, sizeof type) < 0)
        return false;
    if (!strcmp(type, "heartbeat"))
        log_line("GLM HEARTBEAT");
    else if (!strcmp(type, "input_audio_buffer.cleared"))
        log_line("GLM IDLE ACK");
    else if (!strcmp(type, "response.created")) {
        /* GLM can initiate a response while the user is silent. Stop this
           output before it queues seconds of unrequested PCM on the AT link. */
        log_line("CANCEL UNSOLICITED RESPONSE");
        return send_json("{\"type\":\"response.cancel\"}");
    } else if (!strcmp(type, "error"))
        log_line("ASYNC GLM ERROR");
    return true;
}

static bool drain_idle(bool finish_partial) {
    for (;;) {
        int c = message_byte(&idle_message, finish_partial);
        if (c == WOULD_BLOCK)
            return true;
        if (c >= 0) {
            if (idle_length < sizeof idle_json)
                idle_json[idle_length++] = (char)c;
            continue;
        }
        if (c != CONTROL_FRAME && c != END_MESSAGE)
            return false;
        last_event = now_ms();
        if (c == END_MESSAGE && !idle_event())
            return false;
        memset(&idle_message, 0, sizeof idle_message);
        idle_length = 0;
        if (finish_partial)
            return true;
    }
}
void ws_close(void) {
    online = false;
    pong_pending = false;
    tls_close();
}
/* Called only by the owner of USART6, between complete AT transactions. */
bool ws_service(void) {
    if (!online)
        return false;
    uint32_t now = now_ms();
    bool remaining = tls_announced() || idle_message.header_used || idle_message.started;
    unsigned poll_ms = remaining ? 20 : (now - last_audio_activity < 1000 ? 1500 : 350);
    if (now - last_poll < poll_ms)
        return true;
    last_poll = now;
    int available = tls_poll();
    if (available < 0)
        goto lost;
    if (available && !drain_idle(false))
        goto lost;
    if (pong_pending && now - ping_sent >= pong_timeout_ms)
        goto lost;
    if (!pong_pending && now_ms() - last_event >= heartbeat_grace_ms &&
        now_ms() - ping_sent >= heartbeat_grace_ms &&
        now_ms() - last_audio_activity >= heartbeat_grace_ms) {
        ping_token = random_word();
        if (!frame(9, (const uint8_t *)&ping_token, sizeof ping_token))
            goto lost;
        log_line("WS PING");
        ping_sent = now_ms();
        pong_pending = true;
    }
    return true;
lost:
    log_line("WS LOST");
    ws_close();
    return false;
}

bool ws_output_audio(bool enable) {
    if ((idle_message.header_used || idle_message.started || idle_message.frame_ready) &&
        !drain_idle(true))
        return false;
    char update[720];
    snprintf(update, sizeof update,
             "{\"type\":\"session.update\",\"session\":{\"model\":\"glm-realtime\","
             "\"modalities\":%s,\"voice\":\"tongtong\",\"instructions\":"
             "\"仅回答用户明确提交的问题，用一句简短中文。用户静默时保持安静。算术只报答案。\","
             "\"input_audio_format\":\"wav\",\"output_audio_format\":\"pcm\","
             "\"beta_fields\":{\"chat_mode\":\"audio\",\"tts_source\":\"e2e\","
             "\"auto_search\":false,\"greeting_config\":{\"enable\":false}}}}",
             enable ? "[\"text\",\"audio\"]" : "[\"text\"]");
    if (!send_json(update))
        return false;
    for (unsigned i = 0; i < 128; i++) {
        Event e;
        if (!read_event(&e))
            return false;
        if (!strcmp(e.type, "session.updated")) {
            if (e.session_id[0]) {
                if (server_session_id[0] && strcmp(e.session_id, server_session_id)) {
                    log_line("SERVER SESSION ID CHANGED");
                    return false;
                }
                if (server_session_id[0])
                    log_line("SERVER SESSION ID MATCH");
                strcpy(server_session_id, e.session_id);
            }
            if (e.reports_modalities && e.includes_audio != enable)
                log_line("SERVER OUTPUT MODE DIFFERS");
            log_line(enable ? "AUDIO ENABLED" : "STANDBY CONFIRMED");
            return true;
        }
    }
    return false;
}
bool ws_open(const char *key) {
    server_session_id[0] = 0;
    char headers[320];
    snprintf(headers, sizeof headers, "Authorization: Bearer %s\r\n", key);
    bool upgraded = wire_upgrade("open.bigmodel.cn", "/api/paas/v4/realtime", headers);
    memset(headers, 0, sizeof headers);
    if (!upgraded) {
        log_line("WSS UPGRADE FAILED");
        return false;
    }
    log_line("WSS UPGRADE OK");
    memset(&idle_message, 0, sizeof idle_message);
    idle_length = 0;
    if (!ws_output_audio(false))
        return false;
    online = true;
    pong_pending = false;
    last_audio_activity = last_poll = ping_sent = last_event = now_ms();
    return true;
}
static unsigned le32(const uint8_t *p) {
    return p[0] | ((unsigned)p[1] << 8) | ((unsigned)p[2] << 16) | ((unsigned)p[3] << 24);
}
static void set32(uint8_t *p, unsigned v) {
    for (unsigned i = 0; i < 4; i++)
        p[i] = v >> (8 * i);
}
static void header(uint8_t *p, unsigned n) {
    memcpy(p,
           "RIFF\0\0\0\0WAVEfmt \x10\0\0\0\x01\0\x01\0\x40\x1f\0\0\x80\x3e\0\0\x02\0\x10\0"
           "data\0\0\0\0",
           44);
    set32(p + 4, n + 36);
    set32(p + 40, n);
}
bool send_input(const char *file) {
    /* One self-describing WAV in one append. Continuation frames keep memory
       bounded; only the final Base64 block can contain padding. */
    uint8_t block[999], expected[44];
    char msg[1400];
    upload_start = now_ms();
    fixture = !strcmp(file, TEST_WAV);
    int fd = file_open(file, 2);
    if (fd < 0) {
        log_line("INPUT OPEN FAILED");
        return false;
    }
    bool ok = file_read(fd, block, 44) == 44;
    unsigned left = ok ? le32(block + 40) : 0;
    header(expected, left);
    ok = ok && !memcmp(block, expected, 44) && left && left <= 200000 && !(left & 1);
    if (!ok)
        log_line("INPUT WAV INVALID");
    bool first = true;
    unsigned total = left, milestone = 25;
    while (ok && left) {
        unsigned prefix = first ? 44 : 0;
        unsigned n = left > sizeof block - prefix ? sizeof block - prefix : left;
        if (file_read(fd, block + prefix, n) != (int)n) {
            log_line("INPUT READ FAILED");
            ok = false;
            break;
        }
        strcpy(msg, first ? "{\"type\":\"input_audio_buffer.append\",\"audio\":\"" : "");
        size_t off = strlen(msg);
        ok = encode(block, n + prefix, msg + off, sizeof msg - off - 2);
        if (ok) {
            if (n == left)
                strcat(msg, "\"}");
            ok = frame_part(first ? 1 : 0, n == left, (const uint8_t *)msg, strlen(msg));
            last_audio_activity = now_ms();
            if (!ok)
                log_line("INPUT APPEND FAILED");
        }
        left -= n;
        first = false;
        if (ok && (total - left) * 100 / total >= milestone) {
            char progress[64];
            snprintf(progress, sizeof progress, "AUDIO UPLOAD %u/%u source bytes", total - left, total);
            log_line(progress);
            milestone = ((total - left) * 100 / total / 25 + 1) * 25;
        }
    }
    file_close(fd);
    /* The receive loop requests the answer once the server acknowledges this buffer. */
    if (ok && (idle_message.header_used || idle_message.started || idle_message.frame_ready))
        ok = drain_idle(true);
    ok = ok && send_json("{\"type\":\"input_audio_buffer.commit\"}");
    if (ok)
        latency("UPLOAD COMMIT SENT");
    return ok;
}
enum reply_result receive_answer(void) {
    memset(&reply, 0, sizeof reply);
    reply.fd = file_open(REPLY_WAV, 1);
    if (reply.fd < 0)
        return REPLY_BROKEN;
    uint8_t h[44];
    header(h, 0);
    bool ok = file_write(reply.fd, h, 44), done = false;
    uint32_t start = now_ms();
    bool rejected = false, requested = false, started = false;
    expecting_audio = false;
    while (ok && !done && now_ms() - start < 240000) {
        Event e;
        ok = read_event(&e);
        last_audio_activity = now_ms();
        if (!ok)
            log_line("RESPONSE EVENT FAILED");
        if (ok && fixture && started && (strstr(e.fixture_text, "七") ||
            strstr(e.fixture_text, "u4e03") || strchr(e.fixture_text, '7')))
            log_line("FIXTURE ANSWER SEVEN");
        if (ok && !requested && !strcmp(e.type, "input_audio_buffer.committed")) {
            log_line("AUDIO COMMITTED");
            ok = send_json("{\"type\":\"response.create\"}");
            requested = ok;
        }
        if (ok && requested && !strcmp(e.type, "response.created")) {
            log_line("RESPONSE START");
            expecting_audio = started = true;
        }
        if (ok && started && !strcmp(e.type, "response.done")) {
            done = true;
            ok = !strcmp(e.result, "completed");
            if (!ok) {
                rejected = true;
                log_line("RESPONSE INCOMPLETE");
                log_line(e.result);
                if (e.reason[0] &&
                    strspn(e.reason,
                           "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-") ==
                        strlen(e.reason))
                    log_line(e.reason);
            }
        }
    }
    expecting_audio = false;
    fixture = false;
    ok = ok && done && reply.total && !(reply.tail & 1) && flush_pcm() && file_seek_start(reply.fd);
    header(h, reply.total);
    if (ok)
        ok = file_write(reply.fd, h, 44);
    file_close(reply.fd);
    if (ok) {
        char msg[64];
        snprintf(msg, sizeof msg, "CLOUD PCM %u", reply.total);
        log_line(msg);
    }
    return ok ? REPLY_READY : (rejected ? REPLY_REJECTED : REPLY_BROKEN);
}
