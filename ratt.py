#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# --------------------------------------------------------------------------
#  _____       ______________
# |  __ \   /\|__   ____   __|
# | |__) | /  \  | |    | |
# |  _  / / /\ \ | |    | |
# | | \ \/ ____ \| |    | |
# |_|  \_\/    \_\_|    |_|    ... RFID ALL THE THINGS!
#
# A resource access control and telemetry solution for Makerspaces
#
# Developed at MakeIt Labs - New Hampshire's First & Largest Makerspace
# http://www.makeitlabs.com/
#
# Copyright 2018 MakeIt Labs
#
# Permission is hereby granted, free of charge, to any person obtaining a
# copy of this software and associated documentation files (the "Software"),
# to deal in the Software without restriction, including without limitation
# the rights to use, copy, modify, merge, publish, distribute, sublicense,
# and/or sell copies of the Software, and to permit persons to whom the
# Software is furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in
# all copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY,
# WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN
# CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
#
# --------------------------------------------------------------------------
#
# Author: Steve Richardson (steve.richardson@makeitlabs.com)
#

import sys
import os
import signal
import atexit

# Ensure working directory is always the application root directory
_app_dir = os.path.dirname(os.path.abspath(__file__))
if _app_dir:
    os.chdir(_app_dir)

from PyQt5.QtGui import QGuiApplication, QFont
from PyQt5.QtCore import QObject, pyqtSignal, pyqtSlot, QUrl, QTimer, QSocketNotifier
from RattAppEngine import RattAppEngine


class MainApp(QObject):
    app = None
    engine = None

    def __init__(self):
        QObject.__init__(self)
        self.target_fb = None
        self._fb_refresh_timer = None
        self._fb_refresh_fd = None
        self._fb_refresh_size = 0
        self.enableBacklight()
        self.createApp()
        self.setupSignalWakeup()
        self.createEngine()

    def setupSignalWakeup(self):
        # Create self-pipe and notify Qt whenever OS signals arrive
        self.r_fd, self.w_fd = os.pipe()
        os.set_blocking(self.r_fd, False)
        os.set_blocking(self.w_fd, False)
        signal.set_wakeup_fd(self.w_fd)

        self.notifier = QSocketNotifier(self.r_fd, QSocketNotifier.Read, self)
        self.notifier.activated.connect(self.drainWakeup)

        signal.signal(signal.SIGINT, self.sig_handler)
        signal.signal(signal.SIGTERM, self.sig_handler)
        signal.signal(signal.SIGHUP, self.sig_handler)
        atexit.register(self.clearScreen)

    def drainWakeup(self):
        try:
            os.read(self.r_fd, 512)
        except Exception:
            pass

    def enableBacklight(self):
        try:
            # turn on backlight
            fd = open('/sys/class/backlight/fb_st7735r/bl_power', 'w+')
            fd.write('0')
            fd.close()
        except:
            pass

    def clearScreen(self):
        try:
            if self.engine:
                root_objs = self.engine.rootObjects()
                if root_objs:
                    for obj in root_objs:
                        try:
                            from PyQt5.QtCore import QMetaObject
                            QMetaObject.invokeMethod(obj, "showExitScreen")
                        except Exception:
                            pass
            if self.app:
                for _ in range(20):
                    self.app.processEvents()
        except Exception as e:
            print("Error rendering exit screen:", e)

    @staticmethod
    def detectFramebuffer():
        # 1. Identify which framebuffer is ST7789 / fbtft via sysfs
        for fb in ['fb1', 'fb0']:
            name_file = f'/sys/class/graphics/{fb}/name'
            if os.path.exists(name_file):
                try:
                    with open(name_file, 'r') as f:
                        name = f.read().strip().lower()
                        if 'st7789' in name or 'fbtft' in name or 'st7735' in name:
                            return f'/dev/{fb}'
                except Exception:
                    pass

        # 2. Check requested device from environment if it exists
        qpa = os.environ.get('QT_QPA_PLATFORM', '')
        if 'fb=' in qpa:
            for part in qpa.split(':'):
                if part.startswith('fb='):
                    dev = part[3:]
                    if os.path.exists(dev):
                        return dev

        # 3. Standard fallback: fb1 if present (standard on Pi with HDMI), else fb0
        if os.path.exists('/dev/fb1'):
            return '/dev/fb1'
        if os.path.exists('/dev/fb0'):
            return '/dev/fb0'
        return None

    @staticmethod
    def isFbtftFramebuffer(fb_path):
        if not fb_path:
            return False
        fb_name = os.path.basename(fb_path)
        name_file = f'/sys/class/graphics/{fb_name}/name'
        if os.path.exists(name_file):
            try:
                with open(name_file, 'r') as f:
                    name = f.read().strip().lower()
                    return ('st7789' in name or 'fbtft' in name or 'st7735' in name)
            except Exception:
                pass
        return False

    @staticmethod
    def getFramebufferSize(fb_path, fallback_width=320, fallback_height=240):
        fb_name = os.path.basename(fb_path)
        try:
            with open(f'/sys/class/graphics/{fb_name}/stride', 'r') as f:
                stride = int(f.read().strip())
            with open(f'/sys/class/graphics/{fb_name}/virtual_size', 'r') as f:
                parts = f.read().strip().split(',')
                height = int(parts[1])
            if stride > 0 and height > 0:
                return stride * height
        except Exception:
            pass
        return max(0, int(fallback_width) * int(fallback_height) * 2)

    def createApp(self):
        if not self.app:
            self.target_fb = self.detectFramebuffer()
            if self.target_fb:
                os.environ['QT_QPA_PLATFORM'] = f'linuxfb:fb={self.target_fb}'
                print(f"Using display framebuffer: {self.target_fb}")

            self.app = QGuiApplication(sys.argv)

            # Available fonts on RATT image:
            # AR PL UMing CN, AR PL UMing HK, AR PL UMing TW, AR PL UMing TW MBE,
            # Bitstream Vera Sans, Bitstream Vera Sans Mono, Bitstream Vera Serif,
            # DejaVu Sans, DejaVu Sans Condensed, DejaVu Sans Mono,
            # Liberation Mono, Liberation Sans,
            # Monospace, Sans Serif, Serif,
            # Sazanami Gothic, Sazanami Mincho,
            # Ubuntu, Ubuntu Condensed, Ubuntu Light,Ubuntu Mono
            font = QFont("Ubuntu", 12)
            self.app.setFont(font)

    def createEngine(self):
        if not self.engine:
            print("creating engine")
            self.engine = RattAppEngine()
            self.engine.exit.connect(self.exit)
            self.engine.config.configChanged.connect(self.configureFbRefresh)
            self.configureFbRefresh()

    def stopFbRefresh(self):
        if self._fb_refresh_timer:
            try:
                self._fb_refresh_timer.stop()
            except Exception:
                pass
            self._fb_refresh_timer = None
        if self._fb_refresh_fd is not None:
            try:
                os.close(self._fb_refresh_fd)
            except Exception:
                pass
            self._fb_refresh_fd = None
        self._fb_refresh_size = 0

    def configureFbRefresh(self):
        self.stopFbRefresh()

        if not self.engine or not self.target_fb:
            return

        raw_enabled = self.engine.config.value('General.FbDefioRefreshEnabled')
        if isinstance(raw_enabled, str):
            enabled = raw_enabled.strip().lower() in ('1', 'true', 'yes', 'on')
        else:
            enabled = bool(raw_enabled)

        try:
            interval_ms = int(self.engine.config.value('General.FbDefioRefreshIntervalMs'))
        except (TypeError, ValueError):
            interval_ms = 2000

        if not enabled or interval_ms <= 0:
            return

        if not self.isFbtftFramebuffer(self.target_fb):
            return

        fb_size = self.getFramebufferSize(
            self.target_fb,
            self.engine.config.value('General.TftWidth'),
            self.engine.config.value('General.TftHeight'),
        )
        if fb_size < 4:
            return

        try:
            self._fb_refresh_fd = os.open(self.target_fb, os.O_RDWR)
            self._fb_refresh_size = fb_size
        except Exception as e:
            print(f"Unable to open {self.target_fb} for fb_defio refresh safeguard: {e}")
            self._fb_refresh_fd = None
            return

        self._fb_refresh_timer = QTimer(self)
        self._fb_refresh_timer.setInterval(interval_ms)
        self._fb_refresh_timer.timeout.connect(self.refreshFramebuffer)
        self._fb_refresh_timer.start()
        print(f"Enabled fb_defio refresh safeguard on {self.target_fb} (every {interval_ms} ms, size={fb_size} bytes)")

    def refreshFramebuffer(self):
        if self._fb_refresh_fd is None or self._fb_refresh_size < 4:
            return
        try:
            # Touch first and last 2 bytes via pwrite() (bypassing mmap page-fault tracking)
            # so fbtft's dirty_lines_start..dirty_lines_end spans the full display even if
            # fb_defio loses PTE write-protection on upper pages.
            first_px = os.pread(self._fb_refresh_fd, 2, 0)
            last_px = os.pread(self._fb_refresh_fd, 2, self._fb_refresh_size - 2)
            if len(first_px) == 2 and len(last_px) == 2:
                os.pwrite(self._fb_refresh_fd, first_px, 0)
                os.pwrite(self._fb_refresh_fd, last_px, self._fb_refresh_size - 2)
        except Exception as e:
            print(f"Disabling fb_defio refresh safeguard due to error: {e}")
            self.stopFbRefresh()

    def sig_handler(self, sig, frame):
        print('Caught signal %d, exiting.' % sig)
        self.clearScreen()
        import time
        time.sleep(0.1)
        if self.app:
            self.app.exit(0)
        else:
            sys.exit(0)

    @pyqtSlot(int)
    def exit(self, exitCode):
        print("exit, code=", exitCode)
        if exitCode == 2 and self.engine:
            print("reloading qml")
            self.engine.load(QUrl('gui/main.qml'))
        elif self.app:
            self.clearScreen()
            self.app.exit(exitCode)

    def run(self):
        return self.app.exec_()

    def cleanup(self):
        self.stopFbRefresh()
        try:
            signal.set_wakeup_fd(-1)
        except Exception:
            pass
        if hasattr(self, 'notifier') and self.notifier:
            try:
                self.notifier.setEnabled(False)
            except Exception:
                pass
            self.notifier = None
        if hasattr(self, 'engine') and self.engine and hasattr(self.engine, 'logger'):
            try:
                self.engine.logger.close()
            except Exception:
                pass
        self.clearScreen()
        self.engine = None
        self.app = None



if __name__ == '__main__':
    ma = MainApp()
    running = True
    while running:
        r = ma.run()
        if r != 2:
            running = False

    ma.cleanup()
    del ma
    sys.exit(r)
