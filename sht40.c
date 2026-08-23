/*******************************************************************************
 * sht40.c  -  SHT40 temperature + humidity, Guardian Edge
 *
 * Uses the SAME mtb_hal I2C object the BMI270 driver uses. Mixing raw PDL
 * calls with the HAL on one peripheral does not work - the HAL keeps its own
 * transfer state, so direct Cy_SCB_I2C_* calls collide with it. That is why
 * the first scan found nothing on a bus that demonstrably works.
 *
 * CRC and conversion verified in Python against the datasheet vector:
 * CRC{0xBE,0xEF} must equal 0x92.
 ******************************************************************************/

#include <stdint.h>
#include <stdbool.h>
#include <math.h>
#include "cybsp.h"
#include "mtb_hal.h"
#include "sht40.h"

#define SHT40_ADDR      0x44U
#define CMD_MEAS_HI     0xFDU
#define I2C_TIMEOUT_MS  100U

/* the HAL object created by sensor_hub_daq_task.c - remove its 'static' */
extern mtb_hal_i2c_t CYBSP_I2C_CONTROLLER_hal_obj;

/* CRC-8, poly 0x31, init 0xFF */
static uint8_t sht_crc(const uint8_t *d, uint8_t n)
{
    uint8_t crc = 0xFFU;
    for (uint8_t i = 0U; i < n; i++)
    {
        crc ^= d[i];
        for (uint8_t b = 0U; b < 8U; b++)
        {
            crc = (0U != (crc & 0x80U)) ? (uint8_t)((crc << 1) ^ 0x31U)
                                        : (uint8_t)(crc << 1);
        }
    }
    return crc;
}

int sht40_read(sht40_data_t *o)
{
    uint8_t cmd = CMD_MEAS_HI;

    if (CY_RSLT_SUCCESS != mtb_hal_i2c_controller_write(
            &CYBSP_I2C_CONTROLLER_hal_obj, SHT40_ADDR,
            &cmd, 1U, I2C_TIMEOUT_MS, true))
    {
        return SHT40_ERR_WRITE;
    }

    Cy_SysLib_Delay(10U);          /* high precision takes ~8.3 ms */

    uint8_t r[6];
    if (CY_RSLT_SUCCESS != mtb_hal_i2c_controller_read(
            &CYBSP_I2C_CONTROLLER_hal_obj, SHT40_ADDR,
            r, 6U, I2C_TIMEOUT_MS, true))
    {
        return SHT40_ERR_READ;
    }

    if (sht_crc(&r[0], 2U) != r[2]) return SHT40_ERR_CRC;
    if (sht_crc(&r[3], 2U) != r[5]) return SHT40_ERR_CRC;

    uint16_t t_raw = (uint16_t)(((uint16_t)r[0] << 8) | r[1]);
    uint16_t h_raw = (uint16_t)(((uint16_t)r[3] << 8) | r[4]);

    o->t_c = -45.0f + 175.0f * ((float)t_raw / 65535.0f);
    float rh = -6.0f + 125.0f * ((float)h_raw / 65535.0f);
    o->rh = (rh < 0.0f) ? 0.0f : ((rh > 100.0f) ? 100.0f : rh);
    return SHT40_OK;
}

/* Absolute humidity, g/m3.
 * Combustion releases water vapour so this RISES for a fire, while dry heat
 * leaves it flat. Relative humidity falls in BOTH cases and cannot separate
 * them. This is the whole idea behind Guardian Edge. */
float sht40_absolute_humidity(float t_c, float rh_pct)
{
    float es = 6.112f * expf((17.67f * t_c) / (t_c + 243.5f));
    return 216.7f * (es * rh_pct / 100.0f) / (t_c + 273.15f);
}

void sht40_scan_bus(void)
{
    printf("\r\nI2C scan (HAL):\r\n");
    uint8_t dummy = 0U;
    int found = 0;
    for (uint8_t a = 0x08U; a < 0x78U; a++)
    {
        if (CY_RSLT_SUCCESS == mtb_hal_i2c_controller_write(
                &CYBSP_I2C_CONTROLLER_hal_obj, a, &dummy, 1U, 10U, true))
        {
            printf("  0x%02X", a);
            if (a == 0x44U) printf("  <-- SHT40");
            if (a == 0x68U || a == 0x69U) printf("  <-- BMI270");
            if (a == 0x76U || a == 0x77U) printf("  <-- DPS368");
            if (a == 0x30U) printf("  <-- OPTIGA");
            printf("\r\n");
            found++;
        }
    }
    printf("  %d device(s)\r\n\r\n", found);
}

/* [] END OF FILE */
