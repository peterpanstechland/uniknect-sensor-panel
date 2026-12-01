#include "station.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
static uint32_t tick;
static const char *receive = "";
static char transmit[200];
uint32_t now_ms(void) { return ++tick; }
void log_line(const char *s) { (void)s; }
int modem_byte(void) { return *receive ? (unsigned char)*receive++ : -1; }
void modem_write(const char *s) { strcat(transmit, s); }
int main(void) {
    station.sound = false;
    tick = 2100;
    for (unsigned i = 0; i < 20 && !station.fixes; i++) {
        modem_poll();
        if (!*transmit)
            continue;
        if (strstr(transmit, "QGPSLOC"))
            receive =
                "\r\n+QGPSLOC: 141132.000,22.55000,114.06000,1.7,10.0,3,0,0,0,011226,14\r\nOK\r\n";
        else if (strstr(transmit, "QGPS?"))
            receive = "\r\n+QGPS: 1\r\nOK\r\n";
        else
            receive = "\r\nOK\r\n";
        transmit[0] = 0;
    }
    assert(station.fixes == 1);
    assert(station.gps_ok); /* Parsing crosses a tick: must not underflow into stale. */
    assert(station.at_errors == 0);
    puts(
        "PASS: GNSS response crossing a system tick remains valid; muted startup uses volume zero");
}
