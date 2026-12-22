"""AirPlay display receiver for the Airport add-on. Runs UxPlay, so that a Mac can use the screen as a wireless display."""

# This file does not use gateway_addon, so that it can be tested on its own.

import re
import os
import json
import time
import atexit
import shutil
import signal
import threading
import subprocess


HDMI_SINK_NAME = 'airport_hdmi'
MAX_RESTART_DELAY = 60 # seconds
MAX_LOG_SIZE = 1000000 # bytes. One older log of the same size is kept too.
SYSTEM_PLUGINS_DIR = '/usr/lib/aarch64-linux-gnu/gstreamer-1.0' # comes with the Candle disk image


def parse_pin(value):
    """Return '' for no PIN, or the PIN as a string of four digits. Raises ValueError for anything else."""
    if value is None:
        return ''
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise ValueError("the Video PIN must be four digits")
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    pin = str(value).strip()
    if pin == '':
        return ''
    if not re.fullmatch('[0-9]{4}', pin):
        raise ValueError("the Video PIN must be exactly four digits, or empty for no PIN")
    if pin == '0000':
        raise ValueError("UxPlay does not support 0000 as the Video PIN, please choose another one")
    return pin



class VideoReceiver:
    """Keeps one UxPlay process running, in its own thread."""

    def __init__(self, title, addon_path, data_dir, pin='', pipewire=False, debug=False, on_failure=None):
        """
        Initialize the object. This does not start anything yet.

        title -- the name that is shown in the AirPlay list of a Mac or iPhone
        pin -- the value from the add-on settings
        on_failure -- called without arguments if the receiver cannot start. Not used if only the screen is missing.
        """
        self.title = str(title)
        self.data_dir = str(data_dir)
        self.pin_setting = pin
        self.pin = ''
        self.pipewire = bool(pipewire)
        self.DEBUG = bool(debug)
        self.on_failure = on_failure

        # UxPlay and most of the GStreamer plugins that it needs come with this add-on. See build_uxplay.sh
        self.binary = os.path.join(str(addon_path), 'uxplay', 'uxplay')
        self.system_plugins_dir = SYSTEM_PLUGINS_DIR
        self.proc_dir = '/proc'
        self.drm_dir = '/sys/class/drm'

        self.pid_path = os.path.join(self.data_dir, 'video_receiver.pid')
        self.log_path = os.path.join(self.data_dir, 'uxplay.log')
        self.device_id_path = os.path.join(self.data_dir, 'uxplay_device_id')
        self.options_path = os.path.join(self.data_dir, 'uxplayrc') # contains the PIN
        self.register_path = os.path.join(self.data_dir, 'uxplay_devices') # devices that entered the PIN
        self.key_path = os.path.join(self.data_dir, 'uxplay_key.pem')
        self.plugin_links_dir = os.path.join(self.data_dir, 'uxplay_plugins')

        self.environment = dict(os.environ)
        self.environment['DISPLAY'] = ':0'
        self.environment['XDG_RUNTIME_DIR'] = '/run/user/1000'
        self.environment['UXPLAYRC'] = self.options_path
        # Only use the plugins of the add-on, plus those that are linked in plugin_links_dir
        self.environment['GST_PLUGIN_PATH_1_0'] = os.path.join(str(addon_path), 'uxplay', 'gstreamer-1.0')
        self.environment['GST_PLUGIN_SYSTEM_PATH_1_0'] = self.plugin_links_dir
        self.environment['GST_REGISTRY_1_0'] = os.path.join(self.data_dir, 'uxplay_registry.bin')
        self.environment['GST_REGISTRY_FORK'] = 'no' # the separate plugin scanner would not find the libraries of the add-on

        self.lock = threading.Lock() # for the two values below
        self.thread = None
        self.stop_event = threading.Event()
        self.reset()


    def reset(self):
        self.device_id = ''
        self.uxplay = None
        self.uxplay_started_at = 0
        self.unclutter = None
        self.display_misses = 0
        self.restart_delay = 0
        self.next_start = 0
        self.next_lookup = None
        self.failed_lookups = 0
        self.next_slow_check = 0
        self.last_connector = None
        self.sound_error_shown = False


    #
    #  START AND STOP
    #

    def start(self):
        """Start the receiver in the background. Returns False if the PIN setting is not valid."""
        with self.lock:
            if self.thread is not None and self.thread.is_alive() and not self.stop_event.is_set():
                return True
            try:
                self.pin = parse_pin(self.pin_setting)
                valid = True
            except ValueError as ex:
                # Never fall back to a screen that is open to everyone
                print("Error: wireless display not started: " + str(ex))
                valid = False
            if valid:
                # If the previous thread is still cleaning up, then the new one waits for it
                previous_thread = self.thread
                self.stop_event = threading.Event()
                self.thread = threading.Thread(target=self.run, args=(self.stop_event, previous_thread))
                self.thread.daemon = True
                self.thread.start()
                atexit.unregister(self.stop)
                atexit.register(self.stop) # main.py can exit without calling unload
        if not valid and self.on_failure is not None:
            self.on_failure()
        return valid


    def stop(self, wait=True):
        """Stop the receiver. With wait=False this returns immediately, and the thread cleans up by itself."""
        with self.lock:
            self.stop_event.set()
            thread = self.thread
        if wait and thread is not None:
            thread.join(15)
            if thread.is_alive():
                print("Error: Airport video receiver did not stop in time")


    def run(self, stop_event, previous_thread=None):
        """The thread. Checks everything once per second."""
        if previous_thread is not None:
            previous_thread.join()
        if stop_event.is_set():
            return
        self.reset()
        started = False
        try:
            started = self.prepare()
            while started and not stop_event.is_set():
                try:
                    self.check()
                except Exception as ex:
                    print("Error in Airport video receiver: " + str(ex))
                    stop_event.wait(10)
                stop_event.wait(1)
        except Exception as ex:
            print("Error: Airport video receiver could not start: " + str(ex))
        finally:
            self.stop_everything()
            if self.DEBUG:
                print("Airport video receiver thread has ended")
        if not started:
            with self.lock:
                failed = not stop_event.is_set() and stop_event is self.stop_event
                stop_event.set() # so that start() works again
            if failed and self.on_failure is not None:
                self.on_failure()


    def prepare(self):
        self.clean_up_leftovers()

        if shutil.which('xdotool') is None:
            print("Error: the wireless display needs xdotool, which is not installed on this controller")
            return False
        if not os.path.isfile(self.binary):
            print("Error: UxPlay is missing from the Airport add-on. Try installing the add-on again.")
            return False
        os.chmod(self.binary, 0o755) # this can get lost when an add-on is installed
        if not self.link_system_plugins() or self.run_tool([self.binary, '-v']) is None:
            print("Error: the wireless display does not work with this version of the Candle controller software. It needs a 64-bit version that is based on Debian 13 (Trixie).")
            return False

        self.device_id = self.load_device_id()
        self.prepare_pin()
        return True


    def link_system_plugins(self):
        """These two plugins have to match the GStreamer and PipeWire versions of the system. Returns False if one is missing."""
        names = ['libgstcoreelements.so']
        if self.pipewire:
            names.append('libgstpipewire.so')
        os.makedirs(self.plugin_links_dir, exist_ok=True)
        for name in os.listdir(self.plugin_links_dir):
            os.remove(os.path.join(self.plugin_links_dir, name))
        for name in names:
            path = os.path.join(self.system_plugins_dir, name)
            if not os.path.isfile(path):
                return False
            os.symlink(path, os.path.join(self.plugin_links_dir, name))
        return True


    def check(self):
        now = time.monotonic()

        connector = self.get_hdmi_connector()
        slow_check = now >= self.next_slow_check or connector != self.last_connector
        if slow_check:
            self.next_slow_check = now + 10
            self.last_connector = connector
            if self.pipewire:
                self.update_hdmi_sink(connector)

        display_size = self.get_display_size()
        if display_size is None:
            # Allow for a short hiccup before ending someone's session
            self.display_misses += 1
            if self.display_misses == 3:
                if self.DEBUG:
                    print("Airport video: no display")
                self.stop_process(self.uxplay)
                self.stop_process(self.unclutter)
                self.uxplay = None
                self.unclutter = None
                self.save_pids()
                self.restart_delay = 0
                self.next_start = 0
            return
        self.display_misses = 0

        if self.uxplay is not None and self.uxplay.poll() is not None:
            self.handle_exit(now)
        if self.uxplay is None:
            if now >= self.next_start:
                self.start_uxplay(now)
        else:
            self.resize_window(display_size)
            if self.next_lookup is not None and now >= self.next_lookup:
                self.check_announcement(now)

        if slow_check and self.uxplay is not None:
            self.hide_pointer()


    def stop_everything(self):
        self.stop_process(self.uxplay)
        self.stop_process(self.unclutter)
        self.uxplay = None
        self.unclutter = None
        try:
            if self.pipewire:
                self.remove_hdmi_sink()
            self.remove_file(self.pid_path)
        except Exception as ex:
            print("Error cleaning up Airport video receiver: " + str(ex))


    #
    #  UXPLAY
    #

    def get_command(self):
        """The UxPlay command as a list. The PIN itself is in the options file, so that it does not show up in the process list."""
        command = [self.binary,
                    '-n', self.title,
                    '-nh',
                    '-m', self.device_id, # Shairport-sync uses the real address of the controller
                    '-bt709',
                    '-srgb', 'no', # would convert every frame twice
                    '-vsync', 'no',
                    '-vd', 'avdec_h264',
                    '-vc', 'queue max-size-buffers=2 max-size-bytes=0 max-size-time=0 leaky=downstream ! videoconvert',
                    '-vs', 'ximagesink',
                    '-as', 'pipewiresink' if self.pipewire else 'autoaudiosink']
        if self.pin:
            # Without -reg UxPlay lets in any device that claims to have entered the PIN before
            command += ['-reg', self.register_path, '-key', self.key_path]
        return command


    def start_uxplay(self, now):
        command = self.get_command()
        if self.DEBUG:
            print("Starting UxPlay: " + str(command))
            if shutil.which('stdbuf'):
                command = ['stdbuf', '-oL'] + command # makes the log up to date
        self.uxplay = subprocess.Popen(command,
                                        env=self.environment,
                                        stdin=subprocess.DEVNULL,
                                        stdout=subprocess.PIPE if self.DEBUG else subprocess.DEVNULL,
                                        stderr=subprocess.STDOUT,
                                        umask=0o077)
        self.uxplay_started_at = now
        self.next_lookup = now + 10
        self.save_pids()
        if self.DEBUG:
            log_thread = threading.Thread(target=self.write_log, args=(self.uxplay.stdout,))
            log_thread.daemon = True
            log_thread.start()


    def handle_exit(self, now):
        """UxPlay stopped by itself. Plan the next start."""
        if now - self.uxplay_started_at >= MAX_RESTART_DELAY:
            self.restart_delay = 0
        previous_delay = self.restart_delay
        self.restart_delay = min(MAX_RESTART_DELAY, max(2, self.restart_delay * 2))
        self.next_start = now + self.restart_delay
        if self.DEBUG:
            print("UxPlay stopped with code " + str(self.uxplay.returncode) + ". Restarting in " + str(self.restart_delay) + " seconds")
        if self.restart_delay == MAX_RESTART_DELAY and previous_delay != MAX_RESTART_DELAY:
            print("Error: UxPlay keeps stopping. Airport will keep trying once a minute. Enable Debugging to get a log in " + self.log_path)
        self.uxplay = None
        self.save_pids()


    def check_announcement(self, now):
        """
        Check once after each start if other devices can find the wireless display. If the network changes while UxPlay starts,
        which happens when the hotspot restarts, then devices may see its name but can't connect. Starting UxPlay again fixes that.
        """
        self.next_lookup = None
        services = self.run_tool(['avahi-browse', '-rpt', '_airplay._tcp'], timeout=8)
        if services is None:
            return # not possible to check
        for line in services.splitlines():
            if line.startswith('=') and '"deviceid=' + self.device_id.lower() + '"' in line.lower():
                self.failed_lookups = 0
                return
        self.failed_lookups += 1
        if self.failed_lookups > 5:
            print("Error: other devices may not be able to find the wireless display. Try switching it off and on again.")
            self.failed_lookups = 0
            return
        if self.DEBUG:
            print("The wireless display can't be found on the network. Restarting UxPlay.")
        self.stop_process(self.uxplay)
        self.uxplay = None
        self.next_start = now + 5
        self.save_pids()


    def write_log(self, pipe):
        """Copy the output of UxPlay to a log file of limited size, without the PIN."""
        hide = False
        log = None
        try:
            log = open(self.log_path, 'ab')
            for line in pipe:
                # UxPlay shows the PIN in large characters between these two messages
                if b'PAIR-PIN-START' in line:
                    hide = True
                    line = b'(a device was asked for the PIN)\n'
                elif b'ENTER PIN' in line:
                    hide = False
                    continue
                elif hide:
                    continue
                if self.pin:
                    line = line.replace(self.pin.encode(), b'****')
                if log.tell() + len(line) > MAX_LOG_SIZE:
                    log.close()
                    os.replace(self.log_path, self.log_path + '.1')
                    log = open(self.log_path, 'ab')
                log.write(line)
                log.flush()
        except Exception as ex:
            print("Error writing UxPlay log: " + str(ex))
            for line in pipe: # UxPlay would block if nothing reads its output
                pass
        finally:
            if log is not None:
                log.close()
            pipe.close()


    def load_device_id(self):
        """The AirPlay ID of the screen. It is created once, because devices remember it."""
        try:
            with open(self.device_id_path) as f:
                device_id = f.read().strip()
            if re.fullmatch('([0-9A-F]{2}:){5}[0-9A-F]{2}', device_id):
                return device_id
        except FileNotFoundError:
            pass
        address = bytearray(os.urandom(6))
        address[0] = (address[0] & 0xFC) | 0x02 # locally administered, so it is never the address of real hardware
        device_id = ':'.join('%02X' % byte for byte in address)
        self.write_private_file(self.device_id_path, device_id + '\n')
        return device_id


    def prepare_pin(self):
        """Write the UxPlay options file. If the PIN changed, all devices have to enter it again."""
        options = '# Created by the Airport add-on\n'
        if self.pin:
            options += 'pin ' + self.pin + '\n'
        try:
            with open(self.options_path) as f:
                old_options = f.read()
        except FileNotFoundError:
            old_options = None
        if options != old_options:
            self.remove_file(self.register_path)
            self.remove_file(self.key_path)
            self.write_private_file(self.options_path, options)


    def remove_file(self, path):
        try:
            os.remove(path)
        except FileNotFoundError:
            pass


    def write_private_file(self, path, text):
        """Replace a file in one go. Only the current user can read it."""
        temporary_path = path + '.new'
        self.remove_file(temporary_path)
        with os.fdopen(os.open(temporary_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w') as f:
            f.write(text)
        os.replace(temporary_path, path)


    #
    #  PROCESSES
    #

    def run_tool(self, command, timeout=5):
        """Run a short command, given as a list. Returns its output, or None if it failed."""
        try:
            result = subprocess.run(command, env=self.environment, timeout=timeout, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, universal_newlines=True)
            if result.returncode == 0:
                return result.stdout
        except (OSError, subprocess.TimeoutExpired) as ex:
            if self.DEBUG:
                print("Airport video: could not run " + str(command[0]) + ": " + str(ex))
        return None


    def stop_process(self, process):
        """Stop a process that this object started."""
        if process is None or process.poll() is not None:
            return
        process.terminate()
        try:
            process.wait(3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


    def save_pids(self):
        pids = {}
        if self.uxplay is not None:
            pids['uxplay'] = self.uxplay.pid
        if self.unclutter is not None:
            pids['unclutter'] = self.unclutter.pid
        self.write_private_file(self.pid_path, json.dumps(pids))


    def get_process_arguments(self, pid):
        try:
            with open(os.path.join(self.proc_dir, str(pid), 'cmdline'), 'rb') as f:
                return f.read().decode('utf-8', 'replace').split('\0')[:-1]
        except OSError:
            return []


    def is_our_process(self, name, pid):
        """Check that a process ID from the PID file was not reused by another program."""
        arguments = self.get_process_arguments(pid)
        if not arguments or os.path.basename(arguments[0]) != name:
            return False
        if name == 'uxplay':
            return arguments[1:3] == ['-n', self.title]
        return arguments[1:] == ['-idle', '1', '-root']


    def clean_up_leftovers(self):
        """Stop what is still running after a crash of the add-on."""
        if not os.path.exists(self.pid_path):
            return
        try:
            with open(self.pid_path) as f:
                pids = json.load(f)
            for name in ['uxplay', 'unclutter']:
                pid = pids.get(name)
                if not isinstance(pid, int) or pid <= 1:
                    continue
                for stop_signal in [signal.SIGTERM, signal.SIGKILL]:
                    if not self.is_our_process(name, pid):
                        break
                    if self.DEBUG:
                        print("Stopping leftover " + name + " process " + str(pid))
                    try:
                        os.kill(pid, stop_signal)
                    except ProcessLookupError:
                        break
                    deadline = time.monotonic() + 3
                    while self.is_our_process(name, pid) and time.monotonic() < deadline:
                        time.sleep(0.1)
        except Exception as ex:
            print("Error stopping leftover Airport video receiver: " + str(ex))
        if self.pipewire:
            self.remove_hdmi_sink()
        self.remove_file(self.pid_path)


    #
    #  DISPLAY
    #

    def get_display_size(self):
        """Returns width and height, or None if there is no working display."""
        match = re.fullmatch(r'(\d+) (\d+)', str(self.run_tool(['xdotool', 'getdisplaygeometry'])).strip())
        if match is None:
            return None
        return int(match.group(1)), int(match.group(2))


    def resize_window(self, display_size):
        """There is no window manager, so the UxPlay window has to be made full screen here."""
        pattern = '^' + re.sub(r'([][\\.^$*+?(){}|])', r'\\\1', self.title) + '$'
        windows = self.run_tool(['xdotool', 'search', '--onlyvisible', '--name', pattern])
        if not windows:
            return
        for window in windows.split():
            # The search ignores upper and lower case
            if str(self.run_tool(['xdotool', 'getwindowname', window])).rstrip('\n') != self.title:
                continue
            geometry = dict(re.findall(r'^(WIDTH|HEIGHT)=(\d+)$', str(self.run_tool(['xdotool', 'getwindowgeometry', '--shell', window])), re.MULTILINE))
            if len(geometry) != 2:
                continue
            if (int(geometry['WIDTH']), int(geometry['HEIGHT'])) != display_size:
                if self.DEBUG:
                    print("Resizing UxPlay window to " + str(display_size))
                self.run_tool(['xdotool', 'windowmove', window, '0', '0', 'windowsize', window, str(display_size[0]), str(display_size[1])])


    def hide_pointer(self):
        if self.unclutter is not None and self.unclutter.poll() is None:
            return
        if shutil.which('unclutter') is None or self.is_unclutter_running():
            return
        self.unclutter = subprocess.Popen(['unclutter', '-idle', '1', '-root'], env=self.environment, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.save_pids()


    def is_unclutter_running(self):
        for pid in os.listdir(self.proc_dir):
            if pid.isdigit():
                arguments = self.get_process_arguments(pid)
                if arguments and os.path.basename(arguments[0]) == 'unclutter':
                    return True
        return False


    #
    #  HDMI SOUND
    #

    def get_hdmi_connector(self):
        """Returns 'HDMI-A-1' or 'HDMI-A-2' if a screen is connected there, otherwise None."""
        try:
            for name in sorted(os.listdir(self.drm_dir)):
                match = re.fullmatch(r'card\d+-(HDMI-A-[12])', name)
                if match is None:
                    continue
                with open(os.path.join(self.drm_dir, name, 'status')) as f:
                    if f.read().strip() == 'connected':
                        return match.group(1)
        except OSError:
            pass
        return None


    def get_hdmi_sinks(self):
        """Returns our own HDMI sinks and those of others, or None if PipeWire does not answer."""
        output = self.run_tool(['pw-dump'])
        if output is None:
            return None
        own_sinks = []
        other_sinks = []
        for item in json.loads(output):
            properties = (item.get('info') or {}).get('props') or {}
            if properties.get('media.class') != 'Audio/Sink':
                continue
            sink = {'id':str(item['id']), 'path':str(properties.get('api.alsa.path', ''))}
            if properties.get('node.name') == HDMI_SINK_NAME:
                own_sinks.append(sink)
            elif 'hdmi' in (sink['path'] + str(properties.get('node.name', ''))).lower():
                other_sinks.append(sink)
        return own_sinks, other_sinks


    def update_hdmi_sink(self, connector):
        """PipeWire does not always offer the sound output of the screen. If so, add it."""
        sinks = self.get_hdmi_sinks()
        if sinks is None:
            return
        own_sinks, other_sinks = sinks

        wanted_path = None
        if connector is not None and not other_sinks:
            wanted_path = 'hdmi:CARD=vc4hdmi' + str(int(connector[-1]) - 1) + ',DEV=0'
        for sink in own_sinks:
            if sink['path'] != wanted_path:
                self.run_tool(['pw-cli', 'destroy', sink['id']])
        if wanted_path is None or any(sink['path'] == wanted_path for sink in own_sinks):
            return

        # The low priority keeps this from replacing the audio output that Shairport-sync uses
        self.run_tool(['pw-cli', 'create-node', 'adapter',
                        '{ factory.name=api.alsa.pcm.sink node.name=' + HDMI_SINK_NAME + ' node.description="HDMI" media.class=Audio/Sink'
                        + ' api.alsa.path="' + wanted_path + '" api.alsa.period-size=1024 api.alsa.period-num=32 api.alsa.headroom=0'
                        + ' audio.format=S16LE audio.rate=48000 audio.channels=2 audio.position=[ FL FR ]'
                        + ' priority.session=100 object.linger=true }'])
        sinks = self.get_hdmi_sinks()
        if sinks is not None and sinks[0]:
            self.run_tool(['wpctl', 'set-volume', sinks[0][0]['id'], '1.0'])
            self.sound_error_shown = False
        elif not self.sound_error_shown:
            print("Error: Airport could not add the sound output of the screen to PipeWire")
            self.sound_error_shown = True


    def remove_hdmi_sink(self):
        sinks = self.get_hdmi_sinks()
        if sinks is not None:
            for sink in sinks[0]:
                self.run_tool(['pw-cli', 'destroy', sink['id']])
