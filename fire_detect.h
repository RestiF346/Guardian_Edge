/*******************************************************************************
 * fire_detect.h  -  Guardian Edge F1 detector, running on the board
 ******************************************************************************/
#pragma once
#include <stdbool.h>

#if defined(__cplusplus)
extern "C" {
#endif

typedef struct {
    float  temp_c;
    float  rh;
    float  ah;           /* absolute humidity, g/m3          */
    float  dT;           /* temperature slope, degC per min   */
    float  dAH;          /* absolute humidity slope, g/m3/min */
    int    votes;        /* 0..2                              */
    bool   alarm;        /* true on a confirmed event         */
    bool   warm;         /* window is full                    */
} fd_result_t;

void fd_init(void);
void fd_update(float temp_c, float rh, fd_result_t *out);

#if defined(__cplusplus)
}
#endif
