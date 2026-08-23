#!/usr/bin/env python3
"""
Guardian Edge - SIMULATION demo

For the two features not yet implemented on hardware: the drive base and
NPU-based vision. Every line is tagged [SIM] so nobody can mistake it for
a working measurement.

    py sim_demo.py            run all three, pausing between
    py sim_demo.py --motor    drive base only
    py sim_demo.py --ai       vision only
    py sim_demo.py --both     both, no pauses

Take a screenshot of the output and drop it into the slide.
"""

import argparse
import random
import sys
import time

W = 74


def line(ch="-"):
    print(ch * W)


def banner():
    line("=")
    print("  GUARDIAN EDGE  -  SIMULATION MODE".center(W))
    print("  โหมดจำลอง - ยังไม่ได้ทำงานบนฮาร์ดแวร์จริง".center(W))
    line("=")
    print()


def tag(kind, text, delay=0.35):
    stamp = time.strftime("%H:%M:%S")
    print(f"  [SIM] {stamp}  {kind:<7} {text}")
    sys.stdout.flush()
    time.sleep(delay)


# ------------------------------------------------------------------ motor
def motor_demo(rng):
    print("  จำลองระบบขับเคลื่อน - Drive base")
    line()
    tag("MOTOR", "ฐานขับเคลื่อนพร้อมทำงาน  L=0  R=0")
    tag("MOTOR", "เริ่มลาดตระเวน           L=45 R=45   เดินหน้า")

    for step in range(4):
        d = rng.randint(60, 180)
        for _ in range(2):
            tag("SONAR", f"ระยะข้างหน้า {d} ซม.   ปลอดภัย", 0.3)
            d = max(18, d - rng.randint(25, 60))

        tag("SONAR", f"ระยะข้างหน้า {d} ซม.   พบสิ่งกีดขวาง", 0.4)
        if step % 2 == 0:
            tag("MOTOR", "หยุด                     L=0  R=0")
            tag("MOTOR", "เลี้ยวขวา                L=40 R=0   หมุนอยู่กับที่")
        else:
            tag("MOTOR", "หยุด                     L=0  R=0")
            tag("MOTOR", "เลี้ยวซ้าย               L=0  R=40  หมุนอยู่กับที่")
        tag("MOTOR", "เดินหน้าต่อ              L=45 R=45")
        print()

    tag("FIRE", "ได้รับสัญญาณเตือนเพลิงไหม้จากตัวตรวจจับ", 0.5)
    tag("MOTOR", "หยุดฉุกเฉิน              L=0  R=0   ไม่เข้าใกล้จุดเสี่ยง")
    print()


# ------------------------------------------------------------------ vision
def ai_demo(rng):
    print("  จำลอง Edge AI บน NPU - Vision inference")
    line()
    tag("NPU", "โหลดโมเดล  person-detect-int8.tflite   1.2 MB")
    tag("NPU", "จัดสรรหน่วยความจำบน Ethos-U55          ok")
    tag("NPU", "ความละเอียดภาพเข้า 96x96 grayscale")
    print()

    scenes = [
        ("พื้นที่ว่าง ไม่พบบุคคล", 0.03, "ปกติ", 11),
        ("พบบุคคล 1 คน เดินผ่านด้านซ้ายของภาพ", 0.91, "เฝ้าระวัง", 12),
        ("พบบุคคล 1 คน หยุดอยู่หน้ากล้อง", 0.96, "แจ้งเตือน", 12),
        ("พบวัตถุถูกเคลื่อนย้ายจากตำแหน่งเดิม", 0.84, "แจ้งเตือน", 13),
        ("พื้นที่ว่าง ไม่พบบุคคล", 0.05, "ปกติ", 11),
    ]
    for desc, conf, state, ms in scenes:
        jitter = ms + rng.randint(-1, 2)
        tag("NPU", f"inference {jitter} ms", 0.25)
        tag("VISION", f"{desc}", 0.3)
        tag("VISION", f"ความเชื่อมั่น {conf:.2f}   สถานะ: {state}", 0.4)
        if state == "แจ้งเตือน":
            tag("ALERT", "ส่งภาพและข้อความไปยัง Telegram", 0.5)
        print()


# ------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--motor", action="store_true")
    ap.add_argument("--ai", action="store_true")
    ap.add_argument("--both", action="store_true")
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()

    rng = random.Random(a.seed)
    run_motor = a.motor or a.both or not (a.motor or a.ai)
    run_ai = a.ai or a.both or not (a.motor or a.ai)
    pause = not a.both

    banner()

    if run_motor:
        motor_demo(rng)
        if pause and run_ai:
            input("  กด Enter เพื่อดูส่วน Edge AI ...")
            print()

    if run_ai:
        ai_demo(rng)

    line("=")
    print("  ส่วนที่ทำงานจริงบนฮาร์ดแวร์แล้ว:".ljust(W))
    print("    - อ่าน SHT40 และคำนวณความชื้นสัมบูรณ์บน Cortex-M33")
    print("    - ตรวจจับเพลิงไหม้ 2 สัญญาณ พร้อมยืนยัน 3 หน้าต่างเวลา")
    print("    - ตรวจจับการงัดแงะจาก BMI270")
    print("    - แจ้งเตือน Telegram พร้อมภาพและตำแหน่ง")
    print("    - บันทึกเหตุการณ์แบบ hash chain ที่แก้ไขไม่ได้")
    print()
    print("  ส่วนที่ยังจำลองอยู่ (ตามที่แสดงด้านบน):".ljust(W))
    print("    - ระบบขับเคลื่อนและหลบสิ่งกีดขวาง")
    print("    - การอนุมานภาพบน NPU")
    line("=")


if __name__ == "__main__":
    main()
