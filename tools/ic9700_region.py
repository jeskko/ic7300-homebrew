#!/usr/bin/env python3
"""IC-9700 region diodes: which are fitted, and the band plan E firmware (1.50) makes of them.

  ic9700_region.py --port /dev/ttyUSB0 [--baud 19200]    ask the radio (CI-V 1A D5, a read; J and E firmware)
      [--address A2]                                   the radio's CI-V address; 00 = any (needs CI-V Transceive ON)
  ic9700_region.py E9 5F 01                              decode the three matrix bytes
  ic9700_region.py --diodes D311,D312,...                decode a list of fitted diodes

Opening the port raises DTR and RTS. Set USB SEND, USB Keying (CW) and USB Keying (RTTY) to OFF in the radio first
(MENU > SET > Connectors), or it may transmit.  The only thing ever sent is the read request: 1A D0, its neighbour,
is an all reset without a question."""
import argparse
import os
import re
import select
import sys
import termios
import time

# byte = return line IMR0..2, bit = row IMS0..7
DIODES = {'D311': (0, 0), 'D314': (0, 1), 'D317': (0, 2), 'D320': (0, 3), 'D323': (0, 4), 'D326': (0, 5), 'D329': (0, 6),
          'D332': (0, 7), 'D312': (1, 0), 'D315': (1, 1), 'D318': (1, 2), 'D321': (1, 3), 'D324': (1, 4), 'D330': (1, 6),
          'D313': (2, 0), 'D316': (2, 1), 'D319': (2, 2), 'D322': (2, 3)}
PLAN = [0, 1, 2, 2, 3, 4, 5, 6, 7, 8, 0, 0, 0, 0, 0, 0]               # 0x20308728
BANDS = ['144-146, 430-440, 1260-1300 (Japan)', '144-148, 430-450, 1240-1300 (USA)', '144-146, 430-440, 1240-1300 (Europe)',
         '144-146, 430-434 + 435-438, 1240-1245 + 1270-1298 (Italy)', '144-146, 430-440, 1240-1300',
         '144-146, 430-432, 1260-1265 (Taiwan)', '144-146, 430-440, 1260-1300 (Korea)', '144-148, 430-450, 1240-1300 (export)',
         '144-147, 430-440, 1260-1270']
WIDE = '144-148, 430-450, 1240-1300'
FIXED = 'D311 D312 D313 D315 D318 D324 D326 D329 D332'.split()        # in every version of the parts list
VERSIONS = {'USA': 'D323', 'EUR': 'D320 D321 D330', 'ITA': 'D317 D321 D330', 'TPE': 'D317 D320', 'KOR': 'D316 D317 D320 D323',
            'EXP': 'D314', 'Japan (read from one radio)': 'D316'}


def matrix(names):
    m = [0, 0, 0]
    for n in names:
        m[DIODES[n][0]] |= 1 << DIODES[n][1]
    return m


def plan(m):
    return PLAN[sum((m[0] >> b & 1) << 4 - b for b in (1, 2, 3, 4))]


def report(m):
    m = list(m)
    print('matrix bytes  ' + ' '.join('%02X' % b for b in m))
    print('fitted        ' + (' '.join(sorted(n for n, (y, b) in DIODES.items() if m[y] >> b & 1)) or 'none'))
    rest = [(y, b) for y in range(3) for b in range(8) if m[y] >> b & 1 and (y, b) not in DIODES.values()]
    if rest:
        print('no diode in the schematic for (byte, bit):', rest)
    print('same as       ' + (', '.join(v for v, d in VERSIONS.items() if matrix(FIXED + d.split()) == m) or
                              'no known version'))
    print('E firmware    plan %d: %s MHz' % (plan(m), BANDS[plan(m)]))
    if not m[0] >> 5 & 1:
        print('              D326 missing: transmit segments become ' + WIDE)
    if not m[0] >> 7 & 1:
        print('              D332 missing: default band edges become ' + WIDE)
    print('J firmware    always plan 0; the D326 and D332 rules are the same')


def parse(buf):
    """bytes received -> matrix bytes, or None; the radio sends each byte as two nibbles, bit order reversed"""
    f = re.search(rb'\xfe\xfe\xe0([\x02-\xdf])\x1a\xd5([\x00-\x0f]{6})\xfd', buf, re.S)
    if not f:
        return None
    print('answer        %s, CI-V address %02X' % (f[0].hex(' '), f[1][0]))
    n = f[2]
    return [int('{:08b}'.format(n[k] << 4 | n[k + 1])[::-1], 2) for k in (0, 2, 4)]


def ask(port, baud, address=0xa2):
    fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        s = getattr(termios, 'B%d' % baud)
        a = termios.tcgetattr(fd)
        a[:6] = [0, 0, termios.CS8 | termios.CREAD | termios.CLOCAL, 0, s, s]
        termios.tcsetattr(fd, termios.TCSANOW, a)
        termios.tcflush(fd, termios.TCIOFLUSH)
        os.write(fd, bytes([0xfe, 0xfe, address, 0xe0, 0x1a, 0xd5, 0xfd]))
        buf, end = b'', time.time() + 2
        while time.time() < end:
            if select.select([fd], [], [], 0.1)[0]:
                buf += os.read(fd, 256)
                m = parse(buf)
                if m:
                    return m
        sys.exit('no usable answer; received: ' + (buf.hex(' ') or 'nothing') +
                 '\nOnly the request came back (echo)? Then the radio has another CI-V address, see --address.')
    finally:
        os.close(fd)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('bytes', nargs='*')
    p.add_argument('--port')
    p.add_argument('--baud', type=int, default=19200)
    p.add_argument('--address', type=lambda s: int(s, 16), default=0xa2)
    p.add_argument('--diodes')
    a = p.parse_args()
    if a.port:
        report(ask(a.port, a.baud, a.address))
    elif a.diodes:
        report(matrix(a.diodes.split(',')))
    elif len(a.bytes) == 3:
        report([int(b, 16) for b in a.bytes])
    else:
        p.error('give --port, --diodes or three bytes')
