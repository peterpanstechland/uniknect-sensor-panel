#include "audio_files.h"
#include "station.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum job {
    IDLE,
    AT_SYNC,
    ECHO_OFF,
    GPS_STATE,
    GPS_ON,
    GPS_READ,
    REG_READ,
    SIGNAL_READ,
    VOLUME_SET,
    AUDIO_PLAY,
    AUDIO_STATE
};
static enum job active;
static unsigned boot_step, used;
static uint32_t sent_at, last_gps, last_net, last_signal, last_audio, play_at, recovery, last_byte;
static char line[512], answer[256];
static int pending_prompt = -1, playing_prompt = -1, applied_volume = -1, sent_volume;
static uint32_t volume_failed;

void say(int prompt) {
    if (!station.sound || prompt < 0 || prompt >= SAY_COUNT)
        return;
    pending_prompt = prompt;
}
void say_weather(void) {
    if (station.sound && weather.valid && weather.audio_file[0])
        pending_prompt = SAY_COUNT;
    else
        log_line("WEATHER AUDIO NOT READY");
}
static void send_command(enum job job, const char *cmd) {
    active = job;
    sent_at = now_ms();
    answer[0] = 0;
    modem_write(cmd);
    modem_write("\r");
}
static void finished(bool ok, int error) {
    enum job job = active;
    active = IDLE;
    if (!ok) {
        station.at_errors++;
        station.last_error = error;
    }
    switch (job) {
    case AT_SYNC:
        boot_step = ok ? 1 : 0;
        break;
    case ECHO_OFF:
        boot_step = 2;
        break;
    case GPS_STATE:
        station.gps_engine = ok && strstr(answer, "+QGPS: 1");
        boot_step = station.gps_engine ? 4 : 3;
        break;
    case GPS_ON:
        station.gps_engine = ok || error == 504;
        boot_step = 4;
        break;
    case GPS_READ:
        if (ok && !strncmp(answer, "+QGPSLOC:", 9))
            location_received(answer + 9);
        else
            location_lost();
        break;
    case REG_READ:
        if (ok) {
            int n = -1, stat = -1;
            if (sscanf(answer, "+CEREG: %d,%d", &n, &stat) == 2)
                station.lte = stat == 1 || stat == 5;
            else
                station.lte = false;
        } else
            station.lte = false;
        break;
    case SIGNAL_READ:
        if (ok) {
            int r = -1;
            if (sscanf(answer, "+CSQ: %d", &r) == 1)
                station.rssi = r == 99 ? -1 : r;
        }
        break;
    case VOLUME_SET:
        if (ok)
            applied_volume = sent_volume;
        else {
            applied_volume = -1;
            volume_failed = now_ms();
        }
        break;
    case AUDIO_PLAY:
        station.playing = ok;
        play_at = now_ms();
        {
            char msg[80];
            snprintf(msg, sizeof msg, "AUDIO %s prompt=%d error=%d", ok ? "START" : "FAILED",
                     playing_prompt, error);
            log_line(msg);
        }
        break;
    case AUDIO_STATE:
        if (ok && strstr(answer, "+QAUDPLAY: 0")) {
            station.playing = false;
            log_line("AUDIO END / PLAYER IDLE");
        }
        break;
    default:
        break;
    }
}
static void accept_line(void) {
    line[used] = 0;
    used = 0;
    if (!strcmp(line, "+QAUDPLAY: 0")) {
        if (station.playing)
            log_line("AUDIO END / URC");
        station.playing = false;
    }
    if (!active)
        return;
    if (!strcmp(line, "OK")) {
        finished(true, 0);
        return;
    }
    if (!strcmp(line, "ERROR") || !strncmp(line, "+CME ERROR:", 11) ||
        !strncmp(line, "+CMS ERROR:", 11)) {
        int e = -1;
        const char *p = strchr(line, ':');
        if (p)
            e = atoi(p + 1);
        finished(false, e);
        return;
    }
    const char *prefix = active == GPS_READ      ? "+QGPSLOC:"
                         : active == GPS_STATE   ? "+QGPS:"
                         : active == REG_READ    ? "+CEREG:"
                         : active == SIGNAL_READ ? "+CSQ:"
                         : active == AUDIO_STATE ? "+QAUDPLAY:"
                                                 : "~";
    if (!strncmp(line, prefix, strlen(prefix))) {
        strncpy(answer, line, sizeof answer - 1);
        answer[sizeof answer - 1] = 0;
    }
}
void modem_poll(void) {
    uint32_t now = now_ms();
    int b;
    while ((b = modem_byte()) >= 0) {
        last_byte = now;
        if (b == '\n') {
            accept_line();
        } else if (b != '\r' && used < sizeof line - 1)
            line[used++] = (char)b;
        else if (used >= sizeof line - 1) {
            used = 0;
            station.at_errors++;
        }
    }
    now = now_ms(); /* Parsing a new fix can advance the tick; avoid unsigned underflow. */
    if (active && now - sent_at > 2500) {
        finished(false, -2);
        boot_step = 0;
        recovery = now;
        location_lost();
        log_line("AT TIMEOUT / RESYNC");
    }
    if (station.gps_ok && now - station.gps_at > 6500)
        location_lost();
    if (active)
        return;
    if (recovery) {
        if (now - recovery < 1000 || now - last_byte < 500)
            return;
        recovery = 0;
        used = 0;
    }
    if (boot_step == 0) {
        send_command(AT_SYNC, "AT");
        return;
    }
    if (boot_step == 1) {
        send_command(ECHO_OFF, "ATE0");
        return;
    }
    if (boot_step == 2) {
        send_command(GPS_STATE, "AT+QGPS?");
        return;
    }
    if (boot_step == 3) {
        send_command(GPS_ON, "AT+QGPS=1");
        return;
    }
    int desired_volume = station.sound ? station.volume : 0;
    if (!station.sound)
        pending_prompt = -1;
    if (applied_volume != desired_volume && (!volume_failed || now - volume_failed >= 5000)) {
        char cmd[24];
        sent_volume = desired_volume;
        snprintf(cmd, sizeof cmd, "AT+CLVL=%d", desired_volume);
        send_command(VOLUME_SET, cmd);
        return;
    }
    if (pending_prompt >= 0 && !station.playing) {
        char cmd[100];
        playing_prompt = pending_prompt;
        pending_prompt = -1;
        const char *file =
            playing_prompt == SAY_COUNT ? weather.audio_file : audio_files[playing_prompt];
        snprintf(cmd, sizeof cmd, "AT+QAUDPLAY=\"%s\",0", file);
        send_command(AUDIO_PLAY, cmd);
        return;
    }
    if (station.playing && now - last_audio >= 1000) {
        last_audio = now;
        send_command(AUDIO_STATE, "AT+QAUDPLAY?");
        return;
    }
    if (station.playing && now - play_at > 20000) {
        station.playing = false;
        log_line("AUDIO TIMEOUT");
    }
    if (now - last_gps >= 2000) {
        last_gps = now;
        send_command(GPS_READ, "AT+QGPSLOC=2");
        return;
    }
    if (now - last_net >= 10000) {
        last_net = now;
        send_command(REG_READ, "AT+CEREG?");
        return;
    }
    if (now - last_signal >= 15000) {
        last_signal = now;
        send_command(SIGNAL_READ, "AT+CSQ");
    }
}
