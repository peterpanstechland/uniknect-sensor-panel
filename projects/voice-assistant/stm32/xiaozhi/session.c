#include "opus.h"
#include "wire.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static bool online, played, waiting_pong;
static bool fixture;
static unsigned version;
static uint32_t turn_ms, commit_ms, last_event, ping_ms, poll_ms, ping_value;
static char session[96];
static union {
    uint64_t align;
    unsigned char bytes[48000];
} codec;
static Message msg;
static uint8_t payload[4096];
static unsigned filled, kind;

/* Return 1 for a whole message, 0 for no complete message, -1 on disconnect. */
static int packet(bool block) {
    for (;;) {
        int c = message_byte(&msg, block);
        if (c == WOULD_BLOCK)
            return 0;
        if (c == END_MESSAGE || c == CONTROL_FRAME) {
            kind = msg.kind;
            memset(&msg, 0, sizeof msg);
            last_event = now_ms();
            if (c == CONTROL_FRAME)
                continue;
            payload[filled] = 0;
            return 1;
        }
        if (c < 0 || filled >= sizeof payload - 1)
            return -1;
        payload[filled++] = (uint8_t)c;
    }
}
static void elapsed(const char *name) {
    char s[64];
    snprintf(s, sizeof s, "%s %lu ms", name, (unsigned long)(now_ms() - turn_ms));
    log_line(s);
}
bool xz_hello(unsigned v) {
    version = v;
    char hello[196];
    snprintf(hello, sizeof hello,
             "{\"type\":\"hello\",\"version\":%u,\"transport\":\"websocket\","
             "\"audio_params\":{\"format\":\"opus\",\"sample_rate\":16000,\"channels\":1,\"frame_"
             "duration\":60}}",
             v);
    filled = 0;
    memset(&msg, 0, sizeof msg);
    if (!send_json(hello) || packet(true) != 1 || kind != 1)
        return false;
    char type[24], transport[24], format[24];
    const char *s = (char *)payload;
    bool ok = json_field(s, NULL, "type", type, sizeof type) > 0 && !strcmp(type, "hello") &&
              json_field(s, NULL, "transport", transport, sizeof transport) > 0 &&
              !strcmp(transport, "websocket") &&
              json_field(s, NULL, "session_id", session, sizeof session) > 0 &&
              strspn(session, "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_-") ==
                  strlen(session) &&
              json_field(s, "audio_params", "format", format, sizeof format) > 0 &&
              !strcmp(format, "opus");
    if (ok) {
        snprintf(hello, sizeof hello, "XZ HELLO OK / OPUS %d Hz / v%u",
                 json_number(s, "audio_params", "sample_rate", 0), v);
        log_line(hello);
    } else
        log_line("XZ HELLO INVALID");
    filled = 0;
    online = ok;
    waiting_pong = false;
    last_event = poll_ms = now_ms();
    return ok;
}
bool ws_is_open(void) { return online; }
void ws_close(void) {
    online = false;
    tls_close();
}
void ws_pong(const uint8_t *data, unsigned n) {
    if (waiting_pong && n == 4 && !memcmp(data, &ping_value, 4)) {
        waiting_pong = false;
        log_line("WS PONG");
    }
}
bool ws_service(void) {
    if (!online)
        return false;
    if (now_ms() - poll_ms < 200)
        return true;
    poll_ms = now_ms();
    int available = tls_poll();
    if (available < 0)
        goto lost;
    if (available) {
        int r;
        while ((r = packet(false)) > 0) {
            char type[24];
            if (kind == 1 && json_field((char *)payload, NULL, "type", type, sizeof type) > 0 &&
                !strcmp(type, "goodbye"))
                goto lost;
            filled = 0;
        }
        if (r < 0)
            goto lost;
    }
    if (waiting_pong && now_ms() - ping_ms > 15000)
        goto lost;
    if (!waiting_pong && now_ms() - last_event > 25000) {
        ping_value = random_word();
        ping_ms = now_ms();
        waiting_pong = true;
        if (!frame(9, (const uint8_t *)&ping_value, 4))
            goto lost;
    }
    return true;
lost:
    log_line("XZ WS LOST");
    ws_close();
    return false;
}
bool ws_output_audio(bool enable) {
    (void)enable;
    return online;
}
static bool listen_event(const char *state) {
    char event[190];
    snprintf(event, sizeof event,
             "{\"session_id\":\"%s\",\"type\":\"listen\",\"state\":\"%s\",\"mode\":\"manual\"}",
             session, state);
    return send_json(event);
}
static unsigned u32le(const uint8_t *p) {
    return p[0] | ((unsigned)p[1] << 8) | ((unsigned)p[2] << 16) | ((unsigned)p[3] << 24);
}
static void put32(uint8_t *p, unsigned v) {
    for (unsigned i = 0; i < 4; i++)
        p[i] = (uint8_t)(v >> (8 * i));
}
bool send_input(const char *file) {
    turn_ms = now_ms();
    played = false;
    fixture = !strcmp(file, TEST_WAV) || !strcmp(file, LONG_TEST_WAV);
    OpusEncoder *enc = (OpusEncoder *)codec.bytes;
    if (opus_encoder_get_size(1) > (int)sizeof codec ||
        opus_encoder_init(enc, 8000, 1, OPUS_APPLICATION_VOIP) != OPUS_OK ||
        opus_encoder_ctl(enc, OPUS_SET_BITRATE(16000)) != OPUS_OK ||
        opus_encoder_ctl(enc, OPUS_SET_COMPLEXITY(0)) != OPUS_OK) {
        log_line("XZ ENCODER FAILED");
        return false;
    }
    int fd = file_open(file, 2);
    if (fd < 0)
        return false;
    static uint8_t samples[3840], batch[2048];
    uint8_t h[44], encoded[480];
    int16_t pcm[480];
    bool ok = file_read(fd, h, 44) == 44 && !memcmp(h, "RIFF", 4) &&
              !memcmp(h + 8, "WAVEfmt ", 8) && u32le(h + 16) == 16 && u32le(h + 20) == 65537 &&
              u32le(h + 24) == 8000 && u32le(h + 32) == 0x00100002 && !memcmp(h + 36, "data", 4);
    unsigned left = ok ? u32le(h + 40) : 0, frames = 0, bytes = 0;
    ok = left > 0 && left <= 200000 && !(left & 1) && listen_event("start");
    unsigned head = version == 2 ? 16 : version == 3 ? 4 : 0;
    unsigned available = left > sizeof samples ? sizeof samples : left;
    unsigned read_ms = 0, encode_ms = 0, send_ms = 0;
    uint32_t t = now_ms();
    if (ok)
        ok = file_read(fd, samples, available) == (int)available;
    read_ms = now_ms() - t;
    while (ok && left) {
        /* DMA receives the next file block while the CPU encodes this one.
           Finish that AT transaction before sending anything to the socket. */
        unsigned next = left - available;
        if (next > sizeof samples)
            next = sizeof samples;
        t = now_ms();
        int pending = next ? file_read_begin(fd, next) : 0;
        read_ms += now_ms() - t;
        if (pending < 0) {
            ok = false;
            break;
        }
        unsigned pos = 0, used = 0;
        while (ok && pos < available) {
            unsigned n = available - pos > 960 ? 960 : available - pos;
            const uint8_t *raw = samples + pos;
            memset(pcm, 0, sizeof pcm);
            for (unsigned i = 0; i < n; i += 2) {
                int v = (int16_t)(raw[i] | (raw[i + 1] << 8));
                pcm[i / 2] = (int16_t)v;
            }
            t = now_ms();
            int len = opus_encode(enc, pcm, 480, encoded + head, sizeof encoded - head);
            encode_ms += now_ms() - t;
            if (len <= 0) {
                ok = false;
                break;
            }
            if (head) {
                memset(encoded, 0, head);
                if (version == 2)
                    encoded[1] = 2;
                encoded[head - 2] = (unsigned)len >> 8;
                encoded[head - 1] = (uint8_t)len;
            }
            unsigned packed =
                pack_frame(batch + used, sizeof batch - used, 2, true, encoded, len + head);
            if (!packed) {
                ok = false;
                break;
            }
            used += packed;
            frames++;
            bytes += len;
            left -= n;
            pos += n;
        }
        t = now_ms();
        if (next && (file_read_finish(samples, (unsigned)pending) != (int)next))
            ok = false;
        read_ms += now_ms() - t;
        if (ok) {
            t = now_ms();
            ok = tls_send(batch, used);
            send_ms += now_ms() - t;
        }
        available = next;
    }
    file_close(fd);
    if (!ok || !listen_event("stop"))
        return false;
    commit_ms = now_ms();
    if (!strcmp(file, MIC_WAV))
        at_ok("AT+QFDEL=\"" MIC_WAV "\"", 1500);
    char line[80];
    snprintf(line, sizeof line, "XZ UPLOAD %u OPUS FRAMES %u bytes", frames, bytes);
    log_line(line);
    snprintf(line, sizeof line, "XZ FILE WAIT %u / ENCODE %u / SEND %u ms", read_ms, encode_ms,
             send_ms);
    log_line(line);
    elapsed("XZ LISTEN STOP");
    return true;
}

/* Decode the next Opus batch while DMA sends the previous PCM block to UFS.
   The modem receives one AT command at a time; both buffers live in DMA-accessible SRAM. */
#define SPEECH_FILE "UFS:xz_voice.wav"
#define TAIL_FILE "UFS:xz_tail.wav"
#define PCM_RATE 8000u
#define MAX_SAMPLES (PCM_RATE * 180)
#define BLOCK_SAMPLES 2880u
#define START_BLOCK_SAMPLES 1440u  /* three normal 60 ms packets */
#define START_BUFFER_MS 1080u
#define RESUME_BUFFER_MS 1800u
#define MAX_PACKETS (BLOCK_SAMPLES / 20u) /* shortest Opus frame at 8 kHz: 2.5 ms */
static int16_t pcm_blocks[2][BLOCK_SAMPLES];
static uint8_t packets[4096];
static uint16_t packet_sizes[MAX_PACKETS];

typedef struct {
    int fd;
    unsigned count, packed, queued_samples;
    unsigned page, pending, written, total, previous_samples, limit, starts;
    unsigned rate_base, min_lead, submit_ms;
    unsigned last_write_ms, last_write_samples;
    uint32_t first_packet, rate_at, play_at, first_play, last_play_poll;
    bool alternate, previous, playing, slow, finished;
} Playback;

static const char *wav_name(bool alternate) { return alternate ? TAIL_FILE : SPEECH_FILE; }
static void remove_wav(bool alternate) {
    at_ok(alternate ? "AT+QFDEL=\"" TAIL_FILE "\"" : "AT+QFDEL=\"" SPEECH_FILE "\"", 1500);
}
static bool wav_header(int fd, unsigned n) {
    uint8_t h[44] = "RIFF\0\0\0\0WAVEfmt \x10\0\0\0\1\0\1\0\x40\x1f\0\0\x80\x3e\0\0\2\0\x10\0data";
    put32(h + 4, n + 36);
    put32(h + 40, n);
    return file_write(fd, h, 44);
}
static bool update_space(Playback *p) {
    unsigned free = audio_ufs_free();
    /* Leave filesystem allocation overhead and room to prefill the next file
       while this one is still audible. Reclaim each file on its completion URC. */
    unsigned reserve = p->previous ? 0 : free / 4;
    if (reserve > 64000) reserve = 64000;
    if (free < reserve + 16384 + 2 * BLOCK_SAMPLES) {
        log_line("XZ UFS LOW SPACE");
        return false;
    }
    p->limit = p->written + (free - reserve - 16384) / 2;
    return true;
}
static bool open_wav(Playback *p) {
    p->fd = file_open(wav_name(p->alternate), 1);
    return p->fd >= 0 && wav_header(p->fd, MAX_SAMPLES * 2) && update_space(p);
}
static bool seal_wav(Playback *p) {
    bool ok = file_seek_start(p->fd) && wav_header(p->fd, p->written * 2);
    file_close(p->fd);
    p->fd = -1;
    return ok;
}
static bool start_reply(Playback *p) {
    if (!start_wav(wav_name(p->alternate)))
        return false;
    p->play_at = now_ms();
    p->playing = true;
    p->starts++;
    if (p->starts == 1) {
        p->first_play = p->play_at;
        elapsed("XZ PLAY START");
        status("SPEAKING");
    }
    char line[64];
    if (p->starts > 1) {
        snprintf(line, sizeof line, "XZ NEXT PLAY gap=%lu ms",
                 (unsigned long)(p->play_at - playback_end_ms()));
        log_line(line);
    }
    snprintf(line, sizeof line, "XZ PLAY BUFFER %u ms / %s", p->written / 8,
             p->finished ? "TTS ENDED" : "STREAMING");
    log_line(line);
    return true;
}

/* After a genuine shortage give the producer extra headroom for the next
   five seconds. Ignore pipeline fill time when estimating sustained throughput. */
static bool consider_start(Playback *p) {
    unsigned ready = p->written / 8;
    if (!p->rate_base) {
        p->rate_base = ready;
        p->rate_at = now_ms();
    }
    if (p->previous || p->playing || p->finished)
        return true;
    if (!p->slow)
        return ready < START_BUFFER_MS || start_reply(p);
    unsigned span = now_ms() - p->rate_at;
    unsigned added = ready - p->rate_base;
    unsigned reserve = RESUME_BUFFER_MS;
    if (span > added)
        reserve += (unsigned)((uint64_t)(span - added) * 5000 / span);
    return ready < reserve || start_reply(p);
}
static unsigned play_lead_ms(const Playback *p) {
    unsigned ready = p->written / 8;
    unsigned used = now_ms() - p->play_at;
    return ready > used ? ready - used : 0;
}
static bool finish_segment(Playback *p, unsigned samples) {
    unsigned duration = samples / 8;
    if (!wait_local_play(duration + 3000)) {
        log_line("XZ PLAY COMPLETION TIMEOUT");
        return false;
    }
    if (playback_end_ms() - p->play_at + 100 < duration) {
        log_line("XZ PLAY ENDED EARLY");
        return false;
    }
    return true;
}
static bool release_previous(Playback *p) {
    if (!finish_segment(p, p->previous_samples)) return false;
    p->previous = false;
    /* The next file is already open and buffered. Start it before paying the
       filesystem cost of unlinking the previous segment. */
    bool ready = p->finished || p->written / 8 >= (p->slow ? RESUME_BUFFER_MS : START_BUFFER_MS);
    bool ok = !p->written || !ready || start_reply(p);
    remove_wav(!p->alternate);
    return ok;
}
static bool previous_finished(Playback *p) {
    if (local_play_done()) return true;
    uint32_t now = now_ms();
    if (now - p->play_at < p->previous_samples / 8 || now - p->last_play_poll < 80)
        return false;
    p->last_play_poll = now;
    return poll_local_play();
}
static bool prepare_write(Playback *p) {
    if (p->previous) {
        if (previous_finished(p) || p->written + p->pending > p->limit) {
            if (!release_previous(p) || !update_space(p)) return false;
        }
    }
    bool rollover = p->written + p->pending > p->limit;
    if (p->playing) {
        unsigned lead = play_lead_ms(p);
        if (lead < p->min_lead)
            p->min_lead = lead;
        /* A stalled network can exhaust any startup buffer. Seal the exact
           acknowledged prefix before issuing another write to this file. */
        unsigned write_budget = p->last_write_samples
            ? p->last_write_ms * p->pending / p->last_write_samples : 0;
        /* A short write pays a fixed UFS commit cost. Scaling that entire cost
           by the size of the next batch spuriously predicted half-second
           writes while the measured maximum for the turn was only 316 ms. */
        if (write_budget > p->submit_ms) write_budget = p->submit_ms;
        if (lead < 100 + write_budget) {
            log_line("XZ REBUFFER / PRESERVE TAIL");
            p->slow = true;
            rollover = true;
        }
    }
    if (rollover) {
        if (p->written + p->pending > p->limit) log_line("XZ UFS ROTATE");
        if (!seal_wav(p) || (!p->playing && !start_reply(p))) return false;
        p->previous_samples = p->written;
        p->previous = true;
        p->playing = false;
        p->alternate = !p->alternate;
        p->written = p->rate_base = 0;
        if (!open_wav(p)) return false;
    }
    return file_write_begin(p->fd, pcm_blocks[p->page], p->pending * 2);
}
static bool pump(Playback *p, OpusDecoder *dec) {
    unsigned pending = p->pending;
    if (pending && !prepare_write(p)) {
        log_line("XZ PCM WRITE SETUP FAILED");
        return false;
    }
    uint32_t t = now_ms(); /* Exclude any wait for the previous segment to finish. */
    unsigned next_page = p->page ^ 1u;
    unsigned consumed = 0, samples = 0;
    bool ok = true;
    for (unsigned i = 0; i < p->count; i++) {
        int n = opus_decode(dec, packets + consumed, packet_sizes[i],
                            pcm_blocks[next_page] + samples, BLOCK_SAMPLES - samples, 0);
        if (n <= 0) { ok = false; break; }
        samples += (unsigned)n;
        consumed += packet_sizes[i];
    }
    if (pending) {
        /* Finish the transaction even if a malformed packet failed decoding. */
        if (!file_write_finish(pending * 2)) {
            log_line("XZ PCM WRITE ACK FAILED");
            return false;
        }
        unsigned time = now_ms() - t;
        p->last_write_ms = time;
        p->last_write_samples = pending;
        if (time > p->submit_ms) p->submit_ms = time;
        p->written += pending;
        if (ok) ok = consider_start(p);
    }
    p->page = next_page;
    p->pending = samples;
    ok = ok && samples == p->queued_samples;
    p->packed = p->count = p->queued_samples = 0;
    return ok;
}
static bool audio(Playback *p, OpusDecoder *dec) {
    unsigned off = version == 2 ? 16 : version == 3 ? 4 : 0;
    if (filled <= off ||
        (off && (((unsigned)payload[off - 2] << 8) | payload[off - 1]) != filled - off))
        return false;
    unsigned len = filled - off;
    int n = opus_packet_get_nb_samples(payload + off, len, PCM_RATE);
    if (n <= 0 || n > 960 || p->total + (unsigned)n > MAX_SAMPLES)
        return false;
    if (p->fd < 0) {
        remove_wav(true);
        if (!open_wav(p)) return false;
    }
    if (p->count && (p->queued_samples + (unsigned)n > BLOCK_SAMPLES ||
                     p->packed + len > sizeof packets || p->count == MAX_PACKETS)) {
        if (!pump(p, dec)) return false;
    }
    memcpy(packets + p->packed, payload + off, len);
    packet_sizes[p->count++] = len;
    p->packed += len;
    p->queued_samples += n;
    p->total += n;
    unsigned target = !p->starts ? START_BLOCK_SAMPLES : BLOCK_SAMPLES;
    return p->queued_samples < target || pump(p, dec);
}
/* When the receive buffer runs dry, service the speaker before waiting for
   more network bytes. The partially received WebSocket message stays in msg
   and payload. pump() only consumes complete packets from the Opus batch. */
static int next_reply_packet(Playback *p, OpusDecoder *dec) {
    uint32_t start = now_ms();
    for (;;) {
        int result = packet(false);
        if (result) return result;
        if (p->previous && previous_finished(p)) {
            if (!release_previous(p) || !update_space(p)) return -1;
        }
        bool needs_audio = (p->playing && play_lead_ms(p) < 700) ||
                           (p->previous && p->written / 8 < START_BUFFER_MS);
        if (needs_audio && (p->count || p->pending)) {
            if (p->count && !pump(p, dec)) return -1;
            if (p->pending && !pump(p, dec)) return -1;
        }
        int available = tls_poll();
        if (available < 0 || now_ms() - start >= 45000) return -1;
        if (!available) pause_ms(12);
    }
}
enum reply_result receive_answer(void) {
    OpusDecoder *dec = (OpusDecoder *)codec.bytes;
    if (opus_decoder_get_size(1) > (int)sizeof codec || opus_decoder_init(dec, 8000, 1) != OPUS_OK)
        return REPLY_BROKEN;
    Playback p = {.fd = -1, .min_lead = UINT32_MAX};
    bool ok = true, done = false, first = true;
    while (ok && !done && now_ms() - turn_ms < 180000) {
        if (next_reply_packet(&p, dec) != 1) {
            log_line("XZ REPLY PACKET LOST");
            ok = false;
            break;
        }
        if (kind == 2) {
            if (first) {
                p.first_packet = now_ms();
                elapsed("XZ FIRST OPUS");
                first = false;
            }
            ok = audio(&p, dec);
        } else {
            char type[32], state[32];
            if (json_field((char *)payload, NULL, "type", type, sizeof type) > 0) {
                if (!strcmp(type, "stt"))
                    log_line("XZ STT RECEIVED");
                if (!strcmp(type, "goodbye") || !strcmp(type, "error"))
                    ok = false;
                if (!strcmp(type, "tts") &&
                    json_field((char *)payload, NULL, "state", state, sizeof state) > 0) {
                    if (!strcmp(state, "start"))
                        elapsed("XZ TTS START");
                    if (!strcmp(state, "stop"))
                        done = true;
                    if (fixture && !strcmp(state, "sentence_start")) {
                        char text[256];
                        if (json_field((char *)payload, NULL, "text", text, sizeof text) > 0 &&
                            (strstr(text, "七") || strchr(text, '7') || strstr(text, "\\u4e03")))
                            log_line("XZ FIXTURE ANSWER SEVEN");
                    }
                }
            }
        }
        filled = 0;
    }
    ok = ok && done && !first;
    p.finished = true;
    if (ok && !p.previous && !p.playing && p.written / 8 >= 1000)
        ok = start_reply(&p);
    if (ok && p.count) ok = pump(&p, dec);
    if (ok && p.pending) ok = pump(&p, dec);
    if (p.fd >= 0) ok = seal_wav(&p) && ok;
    if (p.previous) ok = release_previous(&p) && ok;
    if (ok && !p.playing) ok = start_reply(&p);
    if (p.playing) ok = finish_segment(&p, p.written) && ok;
    if (ok) {
        char line[120];
        snprintf(line, sizeof line, "XZ PLAY CHECK starts=%u audio=%u elapsed=%lu ms", p.starts,
                 p.total / 8, (unsigned long)(playback_end_ms() - p.first_play));
        log_line(line);
        snprintf(line, sizeof line, "XZ LATENCY upload=%lu cloud=%lu buffer=%lu to_play=%lu ms",
                 (unsigned long)(commit_ms - turn_ms), (unsigned long)(p.first_packet - commit_ms),
                 (unsigned long)(p.first_play - p.first_packet), (unsigned long)(p.first_play - turn_ms));
        log_line(line);
        if (p.min_lead != UINT32_MAX) {
            snprintf(line, sizeof line, "XZ STREAM min_lead=%u max_write=%u ms", p.min_lead, p.submit_ms);
            log_line(line);
        }
    } else {
        char line[100];
        snprintf(line, sizeof line, "XZ REPLY INCOMPLETE stop=%u audio=%u file=%u starts=%u",
                 (unsigned)done, p.total / 8, p.written / 8, p.starts);
        log_line(line);
    }
    remove_wav(p.alternate);
    played = ok;
    return ok ? REPLY_READY : REPLY_BROKEN;
}
bool xiaozhi_played(void) { return played; }
