/*
 * A led strip that passes its frames on to another one, dimmed. ZMK has no fade, so the
 * halves' lighting goes through this: black to full over fade-in-ms whenever it lights, and
 * full to black over the last fade-out-ms before ZMK's idle timeout. This driver owns
 * both supplies and isolates DIN before power-off, including on manual off.
 *
 * SPDX-License-Identifier: MIT
 */

#define DT_DRV_COMPAT led_strip_fade

#include <string.h>

#include <zephyr/device.h>
#include <zephyr/drivers/gpio.h>
#include <zephyr/drivers/led_strip.h>
#include <zephyr/kernel.h>

#include <zmk/event_manager.h>
#include <zmk/events/position_state_changed.h>
#include <zmk/rgb_underglow.h>
#include <zmk/workqueue.h>

#include "led_strip_fade_level.h"

#define STRIP DEVICE_DT_GET(DT_INST_PHANDLE(0, led_strip))
#define LENGTH DT_INST_PROP(0, chain_length)
#define FADE_IN_MS DT_INST_PROP(0, fade_in_ms)
#define FADE_OUT_MS DT_INST_PROP(0, fade_out_ms)
#define STARTUP_MS DT_INST_PROP(0, startup_delay_ms)
#define STEP_MS 10     /* between frames while lighting up; ZMK's own are 50 ms apart */
#define RESTART_MS 200 /* no frame for this long: the lighting was off, so it lights from black */
#define BLACK_MS 750   /* bridge the black portion of ZMK's slowest breathing effect */

BUILD_ASSERT(FADE_OUT_MS < CONFIG_ZMK_IDLE_TIMEOUT, "the fade-out must fit before the idle timeout");
/* firmware/config/ is merged after the shield's settings and could raise the cap: stop the build. */
BUILD_ASSERT(CONFIG_ZMK_RGB_UNDERGLOW_BRT_MAX <= 20,
             "the board's power switch limits the LEDs to a 20 % brightness cap (docs/pcb.md)");

static struct led_rgb frame[LENGTH]; /* the last frame from ZMK, as given */
static uint32_t last_press;          /* one word, so the key listener's write cannot tear */
static uint32_t last_shown;
static int shown; /* the level of the last frame sent, 0 to 256 */
static const struct gpio_dt_spec logic = GPIO_DT_SPEC_INST_GET(0, logic_gpios);
static const struct gpio_dt_spec supply = GPIO_DT_SPEC_INST_GET(0, power_gpios);
static const struct gpio_dt_spec oe = GPIO_DT_SPEC_INST_GET(0, oe_gpios);
static enum { OFF, SETTLING, READY } power_state;
static uint32_t power_started;
static uint32_t last_colour;

static void refresh(struct k_work *work);
static K_WORK_DELAYABLE_DEFINE(refresh_work, refresh);

static int power_down(void) {
    k_work_cancel_delayable(&refresh_work);
    /* Always attempt both rail shutdowns, including after a failed startup or transfer. */
    int isolate = gpio_pin_set_dt(&oe, 0);
    int leds = gpio_pin_set_dt(&supply, 0);
    int vcc = gpio_pin_set_dt(&logic, 0);
    power_state = OFF;
    shown = 0;
    return isolate ? isolate : (leds ? leds : vcc);
}

static int start_power(void) {
    int rc = gpio_pin_set_dt(&logic, 1);
    if (!rc) {
        rc = gpio_pin_set_dt(&supply, 1);
    }
    if (rc) {
        power_down();
        return rc;
    }
    power_started = k_uptime_get_32();
    power_state = SETTLING;
    k_work_reschedule_for_queue(zmk_workqueue_lowprio_work_q(), &refresh_work, K_MSEC(STARTUP_MS));
    return 0;
}

/* Runs only on ZMK's low priority queue (its frames, and refresh), so nothing here races. */
static int show(void) {
    static struct led_rgb out[LENGTH];
    uint32_t now = k_uptime_get_32();
    uint32_t idle = now - last_press;

    bool on = false;
    bool lit = false;
    for (int i = 0; i < LENGTH; i++) {
        lit |= frame[i].r || frame[i].g || frame[i].b;
    }
    /* Don't cycle Q1 on each breathing effect. Explicit off and idle always win.
     * Never start the rails for black, or enable BY after an off frame during startup. */
    if (lit) {
        last_colour = now;
    }
    bool dark = !lit && (power_state != READY || now - last_colour >= BLACK_MS);
    if (zmk_rgb_underglow_get_state(&on) || !on || dark || idle >= CONFIG_ZMK_IDLE_TIMEOUT) {
        int rc = 0;
        if (power_state == READY) {
            memset(out, 0, sizeof(out));
            /* Synchronous SPI transfer, including the configured 100 us reset low. */
            rc = led_strip_update_rgb(STRIP, out, LENGTH);
        }
        int shutdown = power_down();
        return rc ? rc : shutdown;
    }
    if (power_state == OFF) {
        return start_power();
    }
    if (power_state == SETTLING) {
        uint32_t elapsed = now - power_started;
        if (elapsed < STARTUP_MS) {
            k_work_reschedule_for_queue(zmk_workqueue_lowprio_work_q(), &refresh_work,
                                        K_MSEC(STARTUP_MS - elapsed));
            return 0;
        }
        int rc = gpio_pin_set_dt(&oe, 1);
        if (rc) {
            power_down();
            return rc;
        }
        power_state = READY;
        last_shown = now;
    }
    if (now - last_shown > RESTART_MS) {
        shown = 0;
        last_shown = now;
    }
    shown = fade_level(shown, now - last_shown, idle, CONFIG_ZMK_IDLE_TIMEOUT, FADE_IN_MS,
                       FADE_OUT_MS);
    last_shown = now;

    for (int i = 0; i < LENGTH; i++) {
        out[i].r = frame[i].r * shown / 256;
        out[i].g = frame[i].g * shown / 256;
        out[i].b = frame[i].b * shown / 256;
    }
    if (!lit) {
        k_work_reschedule_for_queue(zmk_workqueue_lowprio_work_q(), &refresh_work,
                                    K_MSEC(BLACK_MS - (now - last_colour)));
    } else if (shown < fade_level(256, 0, idle, CONFIG_ZMK_IDLE_TIMEOUT, FADE_IN_MS, FADE_OUT_MS)) {
        k_work_reschedule_for_queue(zmk_workqueue_lowprio_work_q(), &refresh_work,
                                    K_MSEC(STEP_MS));
    }
    int rc = led_strip_update_rgb(STRIP, out, LENGTH);
    if (rc) {
        power_down();
    }
    return rc;
}

static void refresh(struct k_work *work) {
    show();
}

static int fade_update_rgb(const struct device *dev, struct led_rgb *pixels, size_t count) {
    if (count > LENGTH) {
        return -EINVAL;
    }
    /* An incoming frame supersedes any pending fade step or black timeout.
     * show() schedules the next wakeup from the original rail start time. */
    k_work_cancel_delayable(&refresh_work);
    memcpy(frame, pixels, count * sizeof(*pixels));
    memset(frame + count, 0, (LENGTH - count) * sizeof(*pixels));
    return show();
}

static size_t fade_length(const struct device *dev) { return LENGTH; }

static int fade_init(const struct device *dev) {
    const struct gpio_dt_spec *controls[] = {&oe, &supply, &logic};
    for (size_t i = 0; i < ARRAY_SIZE(controls); i++) {
        if (!gpio_is_ready_dt(controls[i])) {
            return -ENODEV;
        }
        int rc = gpio_pin_configure_dt(controls[i], GPIO_OUTPUT_INACTIVE);
        if (rc) {
            return rc;
        }
    }
    return device_is_ready(STRIP) ? 0 : -ENODEV;
}

static int fade_key_listener(const zmk_event_t *eh) {
    last_press = k_uptime_get_32();
    return ZMK_EV_EVENT_BUBBLE;
}

ZMK_LISTENER(led_strip_fade, fade_key_listener);
ZMK_SUBSCRIPTION(led_strip_fade, zmk_position_state_changed);

static DEVICE_API(led_strip, fade_api) = {
    .update_rgb = fade_update_rgb,
    .length = fade_length,
};

DEVICE_DT_INST_DEFINE(0, fade_init, NULL, NULL, NULL, POST_KERNEL, CONFIG_LED_STRIP_INIT_PRIORITY,
                      &fade_api);
