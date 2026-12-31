#!/usr/bin/env python3
"""The stock DSP Program, DSP Data and FPGA image, from the user's own firmware file.

path('dsp_program' | 'dsp_data' | 'fpga') returns scratch/dsp/stock/<name>.bin, unpacked from
$ICOM_FW_DIR/7300_142.dat (default firmware/) the first time. As a script: unpacks all three and prints their paths.

(Until 2026-12-31 these tools read scratch/unpacked/142/ with older, shifted names:
front_cpu.bin = dsp_program, dsp_program.bin = dsp_data, dsp_data.bin = fpga.)
"""
import os, sys
ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
OUT = os.path.join(ROOT, 'scratch', 'dsp', 'stock')


def path(name):
    p = os.path.join(OUT, name + '.bin')
    if not os.path.exists(p):
        sys.path.insert(0, os.path.join(ROOT, 'tools'))
        from icom_fw.dsp_chunks import extract
        os.makedirs(OUT, exist_ok=True)
        fw = os.path.join(os.environ.get('ICOM_FW_DIR', os.path.join(ROOT, 'firmware')), '7300_142.dat')
        for c in extract(open(fw, 'rb').read()):
            assert c.md5_ok, c.name + ': wrong checksum'
            open(os.path.join(OUT, c.name + '.bin'), 'wb').write(c.decompressed)
    return p


if __name__ == '__main__':
    print(*(path(n) for n in ('dsp_program', 'dsp_data', 'fpga')), sep='\n')
