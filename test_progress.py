#!/usr/bin/env python3
# 測試進度解析

import re

test_lines = [
    '[download]   5.5% of 10.72MiB at  1.23MiB/s ETA 00:15',
    '[download]  10.3% of 10.72MiB at  2.45MiB/s ETA 00:08',
    '[download]  99.9% of 10.72MiB at  3.12MiB/s ETA 00:00',
    '[download]  100% of 10.72MiB at  0.00MiB/s ETA 00:00',
]

print("=== 測試進度解析 ===\n")

for line in test_lines:
    percent_match = re.search(r'(\d+(?:\.\d+)?)%', line)
    speed_match = re.search(r'at\s+([\d.]+\w+/s)', line)
    
    if percent_match:
        progress = float(percent_match.group(1))
        speed = speed_match.group(1) if speed_match else '0 MB/s'
        print(f'Line: {line[:55]}...')
        print(f'  Progress: {progress}%, Speed: {speed}')
        print()
    else:
        print(f'ERROR: 無法解析: {line}')

print("=== 測試完成 ===")