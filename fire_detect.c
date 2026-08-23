/*******************************************************************************
 * fire_detect.c  -  Guardian Edge F1 detector, running ON the board
 *
 * Same algorithm as the verified host version: rolling window, least-squares
 * slope on temperature and ABSOLUTE humidity, 2-of-2 vote, N-window confirm,
 * cooldown. Fixed-size buffers, no allocation.
 *
 * Absolute humidity is the point. Combustion releases water vapour so AH
 * rises; dry heat leaves it flat. Relative humidity falls in BOTH cases and
 * cannot separate a fire from a hair dryer.
 ******************************************************************************/

#include <math.h>
#include <string.h>
#include "fire_detect.h"

/* tuned on 20 minutes of real venue baseline */
#define FD_WIN          30      /* samples          */
#define FD_PERIOD_S     1.0f    /* seconds per sample */
#define FD_TH_DT        0.865f  /* degC per minute   */
#define FD_TH_DAH       0.38f   /* g/m3 per minute   */
#define FD_CONFIRM      3
#define FD_COOLDOWN_S   60.0f

static float bufT[FD_WIN], bufA[FD_WIN];
static float xm[FD_WIN], xden;
static int   ri, rn, run_ct;
static bool  latched;
static float cool;

static float abs_humidity(float t, float rh)
{
    float es = 6.112f * expf((17.67f * t) / (t + 243.5f));
    return 216.7f * (es * rh / 100.0f) / (t + 273.15f);
}

static float slope(const float *buf)
{
    if (rn < FD_WIN) return 0.0f;
    float s = 0.0f;
    for (int k = 0; k < FD_WIN; k++) s += buf[(ri + k) % FD_WIN];
    float m = s / (float)FD_WIN, num = 0.0f;
    for (int k = 0; k < FD_WIN; k++) num += xm[k] * (buf[(ri + k) % FD_WIN] - m);
    return num / xden;
}

void fd_init(void)
{
    float mean = (float)(FD_WIN - 1) / 2.0f;
    xden = 0.0f;
    for (int i = 0; i < FD_WIN; i++)
    {
        xm[i] = ((float)i - mean) * FD_PERIOD_S / 60.0f;   /* minutes */
        xden += xm[i] * xm[i];
    }
    memset(bufT, 0, sizeof(bufT));
    memset(bufA, 0, sizeof(bufA));
    ri = 0; rn = 0; run_ct = 0; latched = false; cool = 0.0f;
}

void fd_update(float temp_c, float rh, fd_result_t *o)
{
    float ah = abs_humidity(temp_c, rh);

    bufT[ri] = temp_c;
    bufA[ri] = ah;
    ri = (ri + 1) % FD_WIN;
    if (rn < FD_WIN) rn++;

    float dT  = slope(bufT);
    float dAH = slope(bufA);
    int votes = ((dT > FD_TH_DT) ? 1 : 0) + ((dAH > FD_TH_DAH) ? 1 : 0);

    bool alarm = false;
    if (cool > 0.0f)
    {
        cool -= FD_PERIOD_S;
    }
    else if (rn >= FD_WIN)
    {
        if (votes >= 2) run_ct++;
        else { run_ct = 0; latched = false; }

        if (run_ct >= FD_CONFIRM && !latched)
        {
            latched = true;
            cool = FD_COOLDOWN_S;
            alarm = true;
        }
    }

    o->temp_c = temp_c;
    o->rh     = rh;
    o->ah     = ah;
    o->dT     = dT;
    o->dAH    = dAH;
    o->votes  = votes;
    o->alarm  = alarm;
    o->warm   = (rn >= FD_WIN);
}
