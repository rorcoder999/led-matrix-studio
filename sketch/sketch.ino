/*
 * LED Matrix Studio -- MCU side (STM32U585 / Zephyr)
 *
 * Owns the built-in 8x13 LED matrix and exposes it to the Linux side over
 * the Router Bridge. Two display modes:
 *
 *   STATIC  the frame most recently pushed from the browser (pixel editor,
 *           presets, saved drawings) is held on the matrix
 *   SCROLL  a message is scrolled right-to-left, forever, looping
 *
 * The scroll engine is deliberately non-blocking. The whole message is
 * rasterised ONCE into a buffer of column bytes when scrollText() is called;
 * loop() then just advances a sliding 13-column window using millis().
 * There is no delay() anywhere, so Bridge calls stay responsive while text
 * is scrolling.
 *
 * Wiring: none. Everything used here is on the board.
 */

#include "Arduino_LED_Matrix.h"
#include "Arduino_RouterBridge.h"
#include "fonts.h"

// ---------------------------------------------------------------------------
// Matrix geometry
// ---------------------------------------------------------------------------

#define MATRIX_ROWS 8
#define MATRIX_COLS 13
#define FRAME_LEN   (MATRIX_ROWS * MATRIX_COLS) // 104

ArduinoLEDMatrix matrix;

// The live frame: flat, row-major, 1 = LED on. This is exactly what
// matrix.draw() expects, and is the single source of truth for what the
// panel is showing right now (getFrame() serialises this array).
uint8_t frame[FRAME_LEN];

// ---------------------------------------------------------------------------
// Scroll engine state
// ---------------------------------------------------------------------------

#define MAX_MESSAGE_CHARS 64
#define LETTER_SPACING    1 // blank columns between glyphs
// worst case: every char is a full glyph + spacer, plus one screen of trailing
// gap so the message re-enters cleanly when the buffer wraps.
#define MAX_SCROLL_COLS   (MAX_MESSAGE_CHARS * (FONT_WIDTH + LETTER_SPACING) + MATRIX_COLS)

// Rasterised message: one byte per virtual column, same bit layout as the font
// (bit 0 = top row).
uint8_t  scrollCols[MAX_SCROLL_COLS];
uint16_t scrollLen      = 0;     // columns actually used in scrollCols
uint16_t scrollPos      = 0;     // left edge of the visible window
bool     isScrolling    = false;
uint32_t scrollInterval = 80;    // ms per one-column step
uint32_t lastStepMs     = 0;
String   currentMessage = "";    // echoed back by getStatus()

#define MIN_SCROLL_INTERVAL 10
#define MAX_SCROLL_INTERVAL 2000

// ---------------------------------------------------------------------------
// Frame helpers
// ---------------------------------------------------------------------------

// Serialise `frame` as 104 characters of '0'/'1'. Built in a char buffer
// rather than by String concatenation to avoid 104 reallocations per call --
// this runs on every poll from the browser.
static String frameToString() {
    char buf[FRAME_LEN + 1];
    for (uint16_t i = 0; i < FRAME_LEN; i++) {
        buf[i] = frame[i] ? '1' : '0';
    }
    buf[FRAME_LEN] = '\0';
    return String(buf);
}

static void blankFrame() {
    for (uint16_t i = 0; i < FRAME_LEN; i++) {
        frame[i] = 0;
    }
}

// ---------------------------------------------------------------------------
// Scroll engine
// ---------------------------------------------------------------------------

/*
 * Rasterise `msg` into scrollCols. Called once per scrollText() request --
 * never from loop().
 */
static void buildScrollBuffer(const String &msg) {
    scrollLen = 0;

    for (uint16_t i = 0; i < msg.length(); i++) {
        const uint8_t *glyph = fontGlyph(msg.charAt(i));

        for (uint8_t k = 0; k < FONT_WIDTH && scrollLen < MAX_SCROLL_COLS; k++) {
            scrollCols[scrollLen++] = glyph[k];
        }
        for (uint8_t k = 0; k < LETTER_SPACING && scrollLen < MAX_SCROLL_COLS; k++) {
            scrollCols[scrollLen++] = 0x00;
        }
    }

    // One full screen of blank columns, so that when the sliding window wraps
    // past the end the message scrolls fully off before scrolling back on.
    for (uint8_t k = 0; k < MATRIX_COLS && scrollLen < MAX_SCROLL_COLS; k++) {
        scrollCols[scrollLen++] = 0x00;
    }
}

/*
 * Copy the 13 columns starting at scrollPos into `frame` and push it out.
 * The modulo makes the buffer circular, which is what gives us a seamless
 * infinite loop with no restart logic.
 */
static void renderScrollWindow() {
    for (uint8_t c = 0; c < MATRIX_COLS; c++) {
        uint8_t colByte = scrollCols[(scrollPos + c) % scrollLen];
        for (uint8_t r = 0; r < MATRIX_ROWS; r++) {
            frame[r * MATRIX_COLS + c] = (colByte >> r) & 0x01;
        }
    }
    matrix.draw(frame);
}

// ---------------------------------------------------------------------------
// Bridge-exposed functions
//
// Every one of these takes a String and returns a String -- that is the
// signature the Router Bridge requires, even where the argument is unused.
// ---------------------------------------------------------------------------

// Explicit prototypes: scrollText() calls stopScroll() before its definition,
// and we do not want to depend on the .ino preprocessor's auto-generated ones.
String setFrame(String bits);
String getFrame(String unused);
String clearMatrix(String unused);
String invertMatrix(String unused);
String scrollText(String arg);
String setSpeed(String arg);
String stopScroll(String unused);
String getStatus(String unused);

/*
 * setFrame("0101...") -- 104 chars of '0'/'1', row-major.
 * Switches the panel to STATIC mode. Returns "OK" or "ERR:...".
 */
String setFrame(String bits) {
    if (bits.length() != FRAME_LEN) {
        Monitor.println("setFrame: bad length " + String(bits.length()));
        return String("ERR:len");
    }

    isScrolling = false;
    for (uint16_t i = 0; i < FRAME_LEN; i++) {
        frame[i] = (bits.charAt(i) == '1') ? 1 : 0;
    }
    matrix.draw(frame);
    return String("OK");
}

/* getFrame("") -- what the panel is showing right now, as 104 chars. */
String getFrame(String unused) {
    (void)unused;
    return frameToString();
}

/* clearMatrix("") -- all LEDs off, STATIC mode. Returns the new frame. */
String clearMatrix(String unused) {
    (void)unused;
    isScrolling = false;
    blankFrame();
    matrix.draw(frame);
    return frameToString();
}

/* invertMatrix("") -- flip every pixel, STATIC mode. Returns the new frame. */
String invertMatrix(String unused) {
    (void)unused;
    isScrolling = false;
    for (uint16_t i = 0; i < FRAME_LEN; i++) {
        frame[i] = frame[i] ? 0 : 1;
    }
    matrix.draw(frame);
    return frameToString();
}

/*
 * scrollText("<ms>|<message>") -- e.g. "80|HELLO WORLD".
 * <ms> is milliseconds per one-column step. An empty message stops scrolling.
 * Returns "OK" or "ERR:...".
 */
String scrollText(String arg) {
    String   msg   = arg;
    uint32_t speed = scrollInterval;

    int sep = arg.indexOf('|');
    if (sep >= 0) {
        speed = (uint32_t)arg.substring(0, sep).toInt();
        msg   = arg.substring(sep + 1);
    }

    if (speed < MIN_SCROLL_INTERVAL) speed = MIN_SCROLL_INTERVAL;
    if (speed > MAX_SCROLL_INTERVAL) speed = MAX_SCROLL_INTERVAL;

    if (msg.length() == 0) {
        return stopScroll(String(""));
    }
    if (msg.length() > MAX_MESSAGE_CHARS) {
        msg = msg.substring(0, MAX_MESSAGE_CHARS);
    }

    buildScrollBuffer(msg);
    if (scrollLen == 0) {
        return String("ERR:empty");
    }

    currentMessage = msg;
    scrollInterval = speed;
    scrollPos      = 0;
    lastStepMs     = millis();
    isScrolling    = true;

    // Draw the first window immediately so the change is visible without
    // waiting a full step interval.
    renderScrollWindow();

    Monitor.println("scroll: \"" + msg + "\" @ " + String(speed) + "ms, " +
                    String(scrollLen) + " cols");
    return String("OK");
}

/*
 * setSpeed("<ms>") -- change the step interval without rebuilding the
 * message buffer, so the speed slider can be dragged while text is running.
 */
String setSpeed(String arg) {
    uint32_t speed = (uint32_t)arg.toInt();
    if (speed < MIN_SCROLL_INTERVAL) speed = MIN_SCROLL_INTERVAL;
    if (speed > MAX_SCROLL_INTERVAL) speed = MAX_SCROLL_INTERVAL;
    scrollInterval = speed;
    return String("OK");
}

/* stopScroll("") -- leave SCROLL mode, freezing whatever is on screen. */
String stopScroll(String unused) {
    (void)unused;
    isScrolling    = false;
    currentMessage = "";
    return String("OK");
}

/*
 * getStatus("") -- "<MODE>|<interval_ms>|<message>", e.g.
 *   "SCROLL|80|HELLO"   or   "STATIC|80|"
 */
String getStatus(String unused) {
    (void)unused;
    String s = isScrolling ? String("SCROLL|") : String("STATIC|");
    s += String(scrollInterval);
    s += "|";
    s += currentMessage;
    return s;
}

// ---------------------------------------------------------------------------
// setup / loop
// ---------------------------------------------------------------------------

void setup() {
    matrix.begin();
    blankFrame();
    matrix.draw(frame);

    Bridge.begin();

    // provide_safe() registers a String->String handler callable from Python
    // as Bridge.call("<name>", "<arg>").
    Bridge.provide_safe("setFrame",     setFrame);
    Bridge.provide_safe("getFrame",     getFrame);
    Bridge.provide_safe("clearMatrix",  clearMatrix);
    Bridge.provide_safe("invertMatrix", invertMatrix);
    Bridge.provide_safe("scrollText",   scrollText);
    Bridge.provide_safe("setSpeed",     setSpeed);
    Bridge.provide_safe("stopScroll",   stopScroll);
    Bridge.provide_safe("getStatus",    getStatus);

    Monitor.println("LED Matrix Studio: MCU ready");
}

void loop() {
    // Non-blocking scroll step. No delay() -- loop() returns immediately so
    // incoming Bridge calls are serviced without waiting on the animation.
    if (isScrolling && scrollLen > 0) {
        uint32_t now = millis();
        // Unsigned subtraction, so this stays correct across millis() rollover.
        if (now - lastStepMs >= scrollInterval) {
            lastStepMs = now;
            renderScrollWindow();
            scrollPos = (scrollPos + 1) % scrollLen;
        }
    }
}
