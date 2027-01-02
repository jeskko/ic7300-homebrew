/* DRAFT, 2027-01-02 (second version: HB_PANEL_FB added), for discussion: https://github.com/jeskko/ic7300-homebrew/discussions/5
 * Nothing uses this file yet. Please don't build loaders or apps from it until it is agreed.
 *
 * Homebrew loader <-> app interface, version 7.
 *
 * What is new against version 4:
 *   - extensions by name: api->find("tx") returns the transmitter's table, or 0 if this loader or this
 *     radio doesn't have it. Nobody has to add fields to struct hb_loader_api any more.
 *   - an app file can list the extensions it can't do without (HB_NEEDS).
 *   - the largest app is 1984 KB instead of 1 MB.
 * The version 4 fields keep their places and meaning, so version 4 apps run unchanged. 5 and 6 have been
 * used twice with different meanings; no loader or app of version 7 accepts them.
 *
 * In the comments below, [app] marks what only the app writes, [loader] what only the loader writes.
 */
#ifndef HB_ABI_H
#define HB_ABI_H

#define HB_ABI_VERSION      7u
#define HB_ABI_V4           4u              /* the only older version a loader still runs */
#define HB_APP_MAGIC        0x31304248u     /* "HB01" */

/* RAM: as in version 4. An app may use everything from HB_APP_REGION to HB_HEAP_END as one piece, if it uses
 * neither the framebuffers nor the heap (LA5VNA's big apps). The loader only checks the end.
 * New: HB_PANEL_FB, 128 KB below the loader, also belongs to the running app, normally as the picture for the
 * lower half of the screen (480x136 RGB565, 0x1fe00 bytes). No loader keeps anything there, and an app finds
 * it with any content. 0x205fd000 to 0x205fffff is for neither: patches of the firmware may use it. */
#define HB_PANEL_FB         0x205dd000u
#define HB_PANEL_FB_SIZE    0x00020000u
#define HB_APP_REGION       0x20610000u
#define HB_APP_REGION_SIZE  0x00100000u     /* 1 MB: an app that uses framebuffers and heap */
#define HB_APP_MAX_SIZE     0x001f0000u     /* 1984 KB: what the loader accepts */
#define HB_FB0              0x20710000u
#define HB_FB1              0x20750000u
#define HB_HEAP             0x20790000u
#define HB_HEAP_END         0x20800000u

#define HB_FW_142           0x0142u
#define HB_FW_143           0x0143u

#ifndef __ASSEMBLER__
#include <stddef.h>
#include <stdint.h>

/* ---- the app file ------------------------------------------------------------------------------------ */

/* One extension the app can't do without. In the app:
 *     HB_NEEDS({"tx", 1}, {"ptt", 1});
 * The loader refuses to start the app if one is missing or older, and tells the user which. For anything the
 * app can do without, call find() instead and carry on if it returns 0. */
struct hb_need {
    char name[20];              /* NUL-terminated; an empty name ends the list */
    uint32_t version;           /* the lowest version that will do */
};
#define HB_NEEDS_MAX        16              /* entries, without the one that ends the list */
#define HB_NEEDS(...)       const struct hb_need hb_needs[] = { __VA_ARGS__, {"", 0} }

struct hb_app_header {          /* the first 32 bytes of the file, at HB_APP_REGION */
    uint32_t magic;             /* HB_APP_MAGIC */
    uint32_t abi_version;       /* the version the app was built for */
    uint32_t entry;             /* void entry(struct hb_loader_api *): absolute address */
    uint32_t image_end;         /* end of the app's RAM, with bss and stack */
    /* The rest only if abi_version is 7. In a version 4 file, code may start here. */
    uint32_t needs;             /* address of hb_needs[], inside the file; 0 = needs nothing */
    uint32_t reserved[3];       /* 0. A loader refuses anything else */
};

/* ---- what the app gets ------------------------------------------------------------------------------- */

struct hb_loader_api {
    /* Version 4, unchanged. */
    uint32_t abi_version;               /* [loader] HB_ABI_VERSION */
    uint32_t fw_build;                  /* [loader] HB_FW_142 or HB_FW_143 */
    void (*volatile idle_hook)(void);   /* [app] called once per pass of the UI loop; 0 = no app is running */
    volatile uint32_t input_grab;       /* [app] nonzero: the firmware sees no touch and no keys */
    /* [app] called from the 250 us tick interrupt with each 36-sample block of received audio, 48 kHz. Copy
     * and return: no firmware calls, no floating point, no waiting. */
    void (*volatile audio_hook)(const int16_t *samples, uint32_t n);
    /* Not used. walker6253's version 4 apps write here (their exit_request and runtime_flags), so nothing
     * else may live in these two words. */
    volatile uint32_t old_v4[2];
    /* Version 7. Returns the extension's table, or 0. Always the same answer while an app runs, and it only
     * looks the name up, so it may be called from anywhere. */
    void *(*find)(const char *name);
};
/* This struct doesn't grow any more. Everything new is an extension. */

typedef void (*hb_app_entry_fn)(struct hb_loader_api *api);

/* ---- extensions: the rules --------------------------------------------------------------------------- */

/* Every table starts with these two words.
 *   - Fields are only added at the end. They never move and never change their meaning.
 *   - With every addition, `version` goes up by one and `size` grows.
 *   - Something that can't be done that way gets a new name ("tx2").
 *   - So a newer table is always good for an older app, and an app never has to refuse one for being too new.
 *   - Names: lower case, up to 19 characters. The ones below are agreed here. For one of your own, put your
 *     call sign or GitHub name in front ("k9kj.cwbar"): then nobody has to ask anybody.
 *   - Every extension is optional, for the loader and for the app. */
struct hb_ext {
    uint32_t version;
    uint32_t size;              /* of the whole table, in bytes */
};

/* Is `field` there? For fields added after version 1:  if (HB_HAS(tx, something)) ... */
#define HB_HAS(table, field) \
    ((table) && (table)->ext.size >= offsetof(__typeof__(*(table)), field) + sizeof((table)->field))

/* What a version 7 loader does:
 *   1. It runs version 7 apps, and version 4 apps as before. It refuses all others.
 *   2. Before it starts an app it checks HB_NEEDS. When it refuses an app, it says why on the screen.
 *   3. It fills in the whole struct hb_loader_api again before each start.
 *   4. When the app has ended (idle_hook is 0), it undoes everything the app has set: first it ends a
 *      transmission, then it clears every [app] field here and in all tables. An app should still clean up
 *      after itself.
 *   5. find() returns 0 for what doesn't work on this radio, not only for what isn't built in.
 *   6. Changes to the DSP program are a separate build option, off by default. */

/* ---- "tx": transmit the app's own audio (LA5VNA) ------------------------------------------------------ */

/* A loader may offer this only with all the guards: the transmission ends when the app returns or stops
 * sending audio, at the time limit, when the frequency changes, and also when the app hangs or crashes (the radio
 * may have to restart for that). Call everything on the UI thread. Nothing here waits. */
#define HB_TX_VERSION       1u
#define HB_TX_MAX_MS        360000u     /* the most open() gives, whatever it is asked for */
#define HB_TX_QUEUE         8192u       /* samples: 1.02 s */

enum hb_tx_err {                        /* from open(); 0 = keying */
    HB_TX_ERR_BUSY = 1,                 /* voice memory, or the transmission before, still at work */
    HB_TX_ERR_KEYED,                    /* the radio is already transmitting */
    HB_TX_ERR_MODE,                     /* not a voice mode with DATA off */
    HB_TX_ERR_MOD,                      /* MOD INPUT doesn't include MIC */
    HB_TX_ERR_INHIBITED,                /* band edge, or transmit inhibited */
};

enum hb_tx_end {                        /* why a transmission ended */
    HB_TX_END_NONE, HB_TX_END_DONE, HB_TX_END_ABORT, HB_TX_END_LIMIT, HB_TX_END_RADIO,
    HB_TX_END_NO_TX, HB_TX_END_STARVED, HB_TX_END_HANG, HB_TX_END_FREQ,
};

struct hb_tx_status {                   /* [loader] */
    volatile uint32_t active;           /* nonzero from open() until released, by anyone */
    volatile uint32_t end;              /* enum hb_tx_end, once not active */
    volatile uint32_t ms;               /* since open() */
    volatile uint32_t underruns;        /* 0.75 ms blocks sent as silence: the app was too slow */
    volatile uint32_t limit_ms;         /* the time limit in force */
};

struct hb_tx {
    struct hb_ext ext;
    uint32_t (*open)(uint32_t max_ms);                  /* 0, or enum hb_tx_err */
    uint32_t (*write)(const int16_t *pcm, uint32_t n);  /* 8 kHz; returns how many it took */
    void (*finish)(void);                               /* play out the queue, then release */
    void (*abort)(void);                                /* release now */
    const struct hb_tx_status *status;
    /* Drop the queue, send n samples of `pcm` instead, then as finish(). `pcm` repeats every `period`
     * samples and stays in step with what was written since open(). Returns 0 if it couldn't. */
    uint32_t (*end_with)(const int16_t *pcm, uint32_t n, uint32_t period);
};

/* ---- "ptt": the operator's PTT goes to the app (LA5VNA) ------------------------------------------------ */

/* While claimed, PTT, SEND, the TRANSMIT key and CI-V 1c 00 show up in `held` and don't make the radio
 * transmit; nor does VOX. Afterwards the radio gets PTT back only once it has been let go, so an app that
 * ends never turns into a live microphone. */
#define HB_PTT_VERSION      1u
struct hb_ptt {
    struct hb_ext ext;
    volatile uint32_t claim;            /* [app] nonzero: PTT is the app's */
    volatile uint32_t held;             /* [loader] nonzero: the operator asks to transmit */
};

/* ---- "rxmute": received audio off the speaker (LA5VNA) ------------------------------------------------- */

#define HB_RXMUTE_VERSION   1u
struct hb_rxmute {
    struct hb_ext ext;
    volatile uint32_t on;               /* [app] nonzero: muted. audio_hook still gets the audio */
};

/* ---- "mic": the microphone (LA5VNA) -------------------------------------------------------------------- */

/* If found, the block audio_hook gets is followed by 36 samples of the microphone at 48 kHz, after MIC GAIN:
 * samples[36] to samples[71]. `n` stays 36. */
#define HB_MIC_VERSION      1u
struct hb_mic {
    struct hb_ext ext;
    /* [loader] nonzero: also while the app itself transmits. That needs a changed DSP program (3.13); with
     * Icom's own, the app then hears its own signal. Set only for DSP versions known to work. */
    uint32_t while_tx;
};

/* ---- "decoder": start from the radio's MODE and DECODE screens (IZ0IEN) -------------------------------- */

/* Which modes an app offers stands in the trailer of its file (hb/appmeta.h in IC7300-ICAP-Port). The trailer
 * stays as it is; HB_NEEDS doesn't use it. */
#define HB_DECODER_VERSION  1u
struct hb_decoder {
    struct hb_ext ext;
    volatile uint32_t spectrum;         /* [app] nonzero: the DECODE screen's spectrum shows the received audio */
    /* [loader] 0 = started from the apps menu, 1 to 4 = by this mode of the trailer. If it turns 0 while the
     * app runs, the mode was left: stop. */
    volatile uint32_t launch_mode;
};

/* ---- "window": text on one of the radio's own list screens (IZ0IEN) ------------------------------------ */

/* Call on the UI thread. The loader copies the texts. */
#define HB_WINDOW_VERSION   1u
#define HB_WIN_LINES        8
#define HB_WIN_TEXT         48          /* bytes per line, with the NUL */
#define HB_WIN_EV_ACTION    1u          /* the action row was tapped */
#define HB_WIN_EV_HIDDEN    2u          /* the user left the window */

struct hb_window_text {
    const char *title;
    const char *lines[HB_WIN_LINES];    /* 0 or "" = empty line */
    const char *action;                 /* the action row, for example "STOP"; 0 = none */
};

struct hb_window {
    struct hb_ext ext;
    int (*show)(const struct hb_window_text *w);        /* 0 = shown */
    void (*refresh)(const struct hb_window_text *w);
    void (*hide)(void);
    volatile uint32_t event;            /* HB_WIN_EV_*: the loader sets bits, the app clears them */
};

/* ---- "exit": ask the running app to leave (walker6253) ------------------------------------------------- */

/* The user has opened the apps menu while this app runs. An app that listens returns from main() soon, and the
 * loader then opens the menu. */
#define HB_EXIT_VERSION     1u
struct hb_exit {
    struct hb_ext ext;
    volatile uint32_t listens;          /* [app] nonzero: I look at `request` */
    volatile uint32_t request;          /* [loader] nonzero: please leave */
};

/* ---- "panel": the lower part of the screen (K9KJ) ------------------------------------------------------ */

/* Touches that start at or below `top` go to the app. Keys, dials and all other touches stay with the
 * firmware. input_grab, if set, comes first. Positions are bit 31 | x << 16 | y. */
#define HB_PANEL_VERSION    1u
struct hb_panel {
    struct hb_ext ext;
    volatile uint32_t top;              /* [app] y of the upper edge; 0 = no panel */
    volatile uint32_t touch;            /* [loader] finger now; 0 = none, y = 0: not on the panel */
    volatile uint32_t tap;              /* where a finger left the panel: the loader sets it, the app clears it */
};

/* ---- "task": room for a task of the app's own (IZ0IEN) ------------------------------------------------- */

/* The radio's system has 11 places for tasks and uses them all. If found, the loader has made one more. The app
 * creates its task as IC7300-ICAP-Port does, and ends it itself. OPEN: is this enough, or should the loader
 * start and stop the task? */
#define HB_TASK_VERSION     1u
struct hb_task {
    struct hb_ext ext;
    volatile uint32_t id;               /* [app] the running task, 0 = none. If the app is gone and this isn't 0,
                                         * the loader ends the task */
};

/* ---- checks: these places are fixed for good ----------------------------------------------------------- */

_Static_assert(sizeof(void *) != 4 || offsetof(struct hb_loader_api, audio_hook) == 0x10, "version 4 fields moved");
_Static_assert(sizeof(void *) != 4 || offsetof(struct hb_loader_api, find) == 0x1c, "find() moved");
_Static_assert(sizeof(struct hb_app_header) == 32, "app header");
_Static_assert(sizeof(struct hb_need) == 24, "hb_need");
_Static_assert(HB_PANEL_FB_SIZE >= 480 * 136 * 2, "panel picture");
#endif

#endif
