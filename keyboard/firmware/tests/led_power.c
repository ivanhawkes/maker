/* Host test for the real strip driver's power and frame ordering. Run test_led_power.py.
 * SPDX-License-Identifier: MIT
 */
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

/* Stand-ins for the subset of Zephyr and ZMK the driver uses. */
struct device { int unused; };
struct k_work { int unused; };
struct gpio_dt_spec { char name; };
struct led_rgb { uint8_t r, g, b; };
struct strip_api {
    int (*update_rgb)(const struct device *, struct led_rgb *, size_t);
    size_t (*length)(const struct device *);
};
typedef int zmk_event_t;
#define CONFIG_ZMK_IDLE_TIMEOUT 65000
#define CONFIG_ZMK_RGB_UNDERGLOW_BRT_MAX 20
#define DT_INST_PROP(i, prop) test_##prop
enum { test_chain_length = 28, test_fade_in_ms = 50, test_fade_out_ms = 5000,
       test_startup_delay_ms = 50, test_logic_gpios = 'L', test_power_gpios = 'P',
       test_oe_gpios = 'E' };
#define GPIO_DT_SPEC_INST_GET(i, prop) { test_##prop }
#define BUILD_ASSERT _Static_assert
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define DEVICE_DT_GET(...) NULL
#define DEVICE_API(type, name) const struct strip_api name
#define DEVICE_DT_INST_DEFINE(...)
#define ZMK_LISTENER(...)
#define ZMK_SUBSCRIPTION(...)
#define ZMK_EV_EVENT_BUBBLE 0
#define GPIO_OUTPUT_INACTIVE 0
#define gpio_is_ready_dt(pin) true
#define device_is_ready(dev) true
#define K_WORK_DELAYABLE_DEFINE(name, fn) int name
#define K_MSEC(ms) (ms)
#define k_work_reschedule_for_queue(q, item, delay) (*(item) = (delay))
#define k_work_cancel_delayable(item) (*(item) = 0)
#define k_uptime_get_32() now_ms

static uint32_t now_ms;
static bool enabled;
static char log_events[64], fail;
static size_t used;

static int event(char code) {
    assert(used + 1 < sizeof(log_events));
    log_events[used++] = code;
    log_events[used] = 0;
    return fail == code ? -EIO : 0;
}

static int gpio_pin_set_dt(const struct gpio_dt_spec *pin, int high) {
    return event(high ? pin->name : pin->name + ('a' - 'A'));
}
#define gpio_pin_configure_dt gpio_pin_set_dt

static int zmk_rgb_underglow_get_state(bool *on) {
    *on = enabled;
    return 0;
}

static int led_strip_update_rgb(const struct device *dev, struct led_rgb *pixels, size_t len) {
    assert(len == test_chain_length);
    for (size_t i = 0; i < len; i++) {
        if (pixels[i].r || pixels[i].g || pixels[i].b) {
            return event('F');
        }
    }
    return event('B');
}

#include "../src/led_strip_fade.c"

/* Uppercase enables, lowercase disables. L logic, P LED supply, E output enable,
 * B synchronous black frame, F synchronous colour frame. */
static void expect(const char *sequence) {
    if (strcmp(log_events, sequence)) {
        fprintf(stderr, "Expected %s, got %s\n", sequence, log_events);
        assert(false);
    }
    used = 0;
    log_events[0] = 0;
}

static int send_frame(uint8_t red) {
    struct led_rgb pixel = {.r = red};
    return fade_api.update_rgb(NULL, &pixel, 1);
}

int main(void) {
    assert(fade_init(NULL) == 0);
    expect("epl");
    assert(send_frame(0) == 0);
    expect("epl");
    enabled = true;
    assert(send_frame(51) == 0);
    expect("LP");
    assert(refresh_work == 50);
    now_ms = 49;
    assert(send_frame(51) == 0);
    expect("");
    assert(refresh_work == 1);
    now_ms = 50;
    refresh(NULL);
    expect("EB");
    now_ms = 60;
    refresh(NULL);
    expect("F");
    for (int i = 0; i < 11; i++) {
        now_ms += 50;
        assert(send_frame(0) == 0);
        expect("B");
    }
    now_ms += 50;
    assert(send_frame(51) == 0);
    expect("F");
    enabled = false;
    assert(send_frame(0) == 0);
    expect("Bepl");
    assert(refresh_work == 0);

    /* Sustained black at zero brightness also removes power. */
    enabled = true;
    assert(send_frame(51) == 0);
    now_ms += 50;
    refresh(NULL);
    now_ms += 50;
    assert(send_frame(0) == 0);
    expect("LPEBB");
    assert(refresh_work == 700);
    now_ms += refresh_work;
    refresh(NULL);
    expect("Bepl");

    /* Cancel during settling, then try a stale callback and an idle remote enable. */
    enabled = true;
    assert(send_frame(51) == 0);
    enabled = false;
    assert(send_frame(0) == 0);
    expect("LPepl");
    now_ms += 50;
    refresh(NULL);
    expect("epl");
    now_ms = 65000;
    enabled = true;
    assert(send_frame(51) == 0);
    expect("epl");

    /* Local wake and automatic timeout, even when the incoming frame is still lit. */
    fade_key_listener(NULL);
    assert(send_frame(51) == 0);
    now_ms += 50;
    refresh(NULL);
    expect("LPEB");
    now_ms = 130000;
    assert(send_frame(51) == 0);
    expect("Bepl");

    /* GPIO startup error, failed transfer, and the uptime counter wrapping. */
    now_ms = UINT32_MAX - 20;
    fade_key_listener(NULL);
    fail = 'P';
    assert(send_frame(51) == -EIO);
    expect("LPepl");
    fail = 'B';
    assert(send_frame(51) == 0);
    now_ms += 50;
    assert(send_frame(51) == -EIO);
    expect("LPEBepl");
    assert(power_state == OFF);
    assert(refresh_work == 0);
    puts("LED power sequencing: ok");
}
