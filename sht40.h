/*******************************************************************************
 * sht40.h  -  SHT40 temperature + humidity, Guardian Edge
 ******************************************************************************/

#pragma once

#include <stdio.h>
#include <string.h>

#if defined(__cplusplus)
extern "C" {
#endif

typedef struct
{
    float t_c;      /* temperature, degrees C */
    float rh;       /* relative humidity, %   */
} sht40_data_t;

#define SHT40_OK          0
#define SHT40_ERR_WRITE  -1     /* no ACK - wrong bus or sensor absent */
#define SHT40_ERR_READ   -2     /* read transfer failed                */
#define SHT40_ERR_CRC    -3     /* checksum bad - noise on the bus     */

/* Read one measurement. Returns SHT40_OK or one of the errors above. */
int sht40_read(sht40_data_t *o);

/* Absolute humidity in g/m3 - the fire vs hair-dryer discriminator. */
float sht40_absolute_humidity(float t_c, float rh_pct);

/* Print every device that answers on the bus. */
void sht40_scan_bus(void);

#if defined(__cplusplus)
}
#endif

/* [] END OF FILE */
