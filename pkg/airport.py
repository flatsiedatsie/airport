"""Airport adapter for Candle Controller / WebThings Gateway."""

# built shairport-sync with: 
# ./configure --sysconfdir=/home/pi/.webthings/data/airport --with-alsa --with-soxr --with-avahi --with-ssl=openssl --with-airplay-2 --with-libdaemon

# built nqptp with default options

import re
import os
import sys
import stat
import base64
import select
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'lib'))

# Allows Pipewire audio to work
os.environ["XDG_RUNTIME_DIR"] = "/run/user/1000"
os.environ["DBUS_SESSION_BUS_ADDRESS"] = "unix:path=/run/user/1000/bus"

import json
import socket
import threading
import subprocess


from gateway_addon import Database, Adapter, Device, Property

try:
    from .video_receiver import VideoReceiver
except Exception as ex:
    # Audio streaming should keep working if there is a problem with the video part
    print("Error: Airport video receiver is not available: " + str(ex))
    VideoReceiver = None

_TIMEOUT = 3

_CONFIG_PATHS = [
    os.path.join(os.path.expanduser('~'), '.webthings', 'config'),
]

if 'WEBTHINGS_HOME' in os.environ:
    _CONFIG_PATHS.insert(0, os.path.join(os.environ['WEBTHINGS_HOME'], 'config'))



class AirportAdapter(Adapter):
    """Adapter for AirPlay"""

    def __init__(self, verbose=True):
        """
        Initialize the object.

        verbose -- whether or not to enable verbose logging
        """
        
        self.addon_name = 'airport'
        self.name = self.__class__.__name__
        self.ready = False
        Adapter.__init__(self, self.addon_name, self.addon_name, verbose=verbose)
        #print("Adapter ID = " + self.get_id())

        self.running = True
        self.thread_should_stop = threading.Event()
        self.ready = False
        #self.pairing = False
        self.DEBUG = False
        self.audio = True
        self.video_pin = ''
        self.video_receiver = None

        self.addon_path = os.path.join(self.user_profile['addonsDir'], self.addon_name)
        self.data_dir = os.path.join(self.user_profile['dataDir'], self.addon_name)
        self.persistence_file_path = os.path.join(self.user_profile['dataDir'], self.addon_name,'persistence.json')
        
        if not os.path.isdir(self.data_dir):
            os.system('mkdir -p ' + str(self.data_dir))
        
        # Get configuration
        try:
            self.add_from_config()
        except Exception as ex:
            print("Error loading config: " + str(ex))

        # Shairport-sync is only included as a 64 bit binary
        self.bits = 64
        try:
            self.bits = int(run_command('getconf LONG_BIT'))
        except Exception as ex:
            print("caught error getting bits of system: " + str(ex))
        if self.DEBUG:
            print("System bits: " + str(self.bits))
        if self.bits != 64:
            print("Error: Airport requires a 64 bit system. Audio streaming will not be available.")
        
        self.pipewire_enabled = False
        if '/pipewire' in str(run_command('ps aux | grep pipewire')):
            self.pipewire_enabled = True
        
        
        
        # Get audio controls
        self.audio_controls = get_audio_controls()
        if self.DEBUG:
            print(str(self.audio_controls))


        # Get persistent data
        try:
            with open(self.persistence_file_path) as f:
                self.persistent_data = json.load(f)
                if self.DEBUG:
                    print("Persistent data was loaded successfully.")
        except:
            #print("Could not load persistent data (if you just installed the add-on then this is normal)")
            default_audio_output = ''
            if len(self.audio_controls) > 0:
                default_audio_output = str(self.audio_controls[0]['human_device_name'])
            self.persistent_data = {'audio_output': default_audio_output}
        
        
        if not 'state' in self.persistent_data:
            self.persistent_data['state'] = True
            self.save_persistent_data()
        
        # The wireless display. It uses quite some memory, so it is off until the user switches it on.
        if not 'screen' in self.persistent_data:
            self.persistent_data['screen'] = False
        
        if self.DEBUG:
            print("persistent data: " + str(self.persistent_data))

        
        
        
        kill_process('shairport')
        kill_process('nqptp')

        # SHAIRPORT
        self.shairport_library_path = os.path.join(self.addon_path, 'shairport64')
        self.shairport_path = os.path.join(self.shairport_library_path, 'shairport') # binary
        
        self.shairport_default_conf_path = os.path.join(self.shairport_library_path, 'shairport_default.conf')
        self.shairport_conf_path = os.path.join(self.data_dir,'shairport.conf') # The default file is modified and copied into this file
        
        # export LD_LIBRARY_PATH=$LD_LIBRARY_PATH:/your/custom/path/

        # /lib/ld-linux.so.2 --library-path PATH EXECUTABLE
        # /lib/ld-linux-aarch64.so.1 --library-path /home/pi/.webthings/addons/airport/shairport64
        
        if os.path.isfile('/lib/ld-linux-aarch64.so.1'):
            self.shairport_start_command = "cd /; /lib/ld-linux-aarch64.so.1 --library-path " + str(self.shairport_library_path) + " "  + self.shairport_path
        else:
            self.shairport_start_command = "cd /; LD_LIBRARY_PATH=" + str(self.shairport_library_path) + " "  + self.shairport_path
        self.shairport_start_command += " -c " + str(self.shairport_conf_path)
        if self.DEBUG:
            self.shairport_start_command += " -v"
        if self.pipewire_enabled:
            self.shairport_start_command += " -o pipewire"
            
        
        self.nqptp_path = os.path.join(self.shairport_library_path, 'nqptp') # binary
        self.nqptp_start_command = "LD_LIBRARY_PATH='" + self.shairport_library_path + "' sudo "  + self.nqptp_path + " &"
        
        # Shairport-sync writes song metadata to this named pipe. The path is also set in shairport.conf
        self.metadata_pipe_path = '/tmp/shairport-sync-metadata'
        
        
        os.system("chmod +x " + str(self.shairport_path))
        os.system("chmod +x " + str(self.nqptp_path))
        
        
        # Get hostname
        try:
            self.hostname = str(socket.gethostname())
            self.hostname = self.hostname.title()
        except:
            if self.DEBUG:
                print("failed to get hostname")
            self.hostname = 'Candle'
                
        
        
        # TODO: DEV TEMPORARY    
        #self.DEBUG = True
        
        
        
        self.metadata = {"artist":"","album":"","title":""}
        
        if self.DEBUG:
            print("starting metadata reader thread")
        self.metadata_reader_thread = threading.Thread(target=self.metadata_reader)
        self.metadata_reader_thread.daemon = True
        self.metadata_reader_thread.start()
        

        # create list of human readable audio-only output options for Shairport-sync
        self.audio_output_options = []
        for option in self.audio_controls:
            self.audio_output_options.append( option['human_device_name'] )


        # Create Airport device
        try:
            airport_device = AirportDevice(self, self.audio_output_options)
            #print("airport device: " + str(airport_device));
            self.handle_device_added( airport_device )
            if self.DEBUG:
                print("airport device created")

        except Exception as ex:
            if self.DEBUG:
                print("\nCaught error creating airport device: " + str(ex))
            

        # Start streaming servers
        if self.audio:
            if self.DEBUG:
                print("Enabling Shairport-sync airplay audio receiver")
        
        
            
        if self.devices['airport'] != None:
            self.devices['airport'].properties['state'].update( bool(self.persistent_data['state']) )
        
        if bool(self.persistent_data['state']) == True:
            self.set_audio_output()
        
        
        # The video receiver runs in its own thread, so it cannot delay the audio part
        try:
            if VideoReceiver != None:
                self.video_receiver = VideoReceiver(str(self.hostname) + ' screen', self.addon_path, self.data_dir, self.video_pin, self.pipewire_enabled, self.DEBUG, self.handle_screen_failure)
                if self.persistent_data['screen'] != True:
                    self.video_receiver.clean_up_leftovers()
        except Exception as ex:
            print("Error preparing video receiver: " + str(ex))
        if self.persistent_data['screen'] == True:
            self.set_screen(True)

        if self.DEBUG:
            print("End of Airport adapter init process")
        self.ready = True





    def metadata_reader(self):
        """Read song metadata from the Shairport-sync pipe until the add-on stops."""
        while not self.thread_should_stop.is_set():
            pipe = None
            try:
                if os.path.exists(self.metadata_pipe_path) and stat.S_ISFIFO(os.stat(self.metadata_pipe_path).st_mode):
                    # Read-write keeps the pipe open when Shairport-sync closes its end between items
                    pipe = os.open(self.metadata_pipe_path, os.O_RDWR | os.O_NONBLOCK)
                    self.read_metadata_pipe(pipe)
            except Exception as ex:
                if self.DEBUG:
                    print("caught error in metadata_reader: " + str(ex))
            finally:
                if pipe is not None:
                    os.close(pipe)
            self.thread_should_stop.wait(0.5)
        
        if self.DEBUG:
            print("metadata_reader is beyond while loop")
        

    def read_metadata_pipe(self, pipe):
        """Handle metadata items until the pipe is removed or replaced."""
        item_pattern = re.compile(rb'<item><type>([0-9a-fA-F]{8})</type><code>([0-9a-fA-F]{8})</code><length>\d+</length>(?:\s*<data encoding="base64">([^<]*)</data>)?\s*</item>')
        keys = {b'asar':'artist', b'asal':'album', b'minm':'title'}
        pending = None # Collects the metadata of one song, between the 'mdst' and 'mden' codes
        data = b''
        
        while not self.thread_should_stop.is_set():
            readable, _, _ = select.select([pipe], [], [], 1)
            if not readable:
                if not os.path.exists(self.metadata_pipe_path) or os.stat(self.metadata_pipe_path).st_ino != os.fstat(pipe).st_ino:
                    return
                continue
            data += os.read(pipe, 65536)
            
            # Only parse complete items. The remainder is kept for the next round.
            end = data.rfind(b'</item>')
            if end == -1:
                continue
            end += len(b'</item>')
            complete = data[:end]
            data = data[end:]
            
            for item_type, code, payload in item_pattern.findall(complete):
                item_type = bytes.fromhex(item_type.decode())
                code = bytes.fromhex(code.decode())
                
                if item_type == b'ssnc' and code == b'mdst':
                    pending = {"artist":"","album":"","title":""}
                elif item_type == b'ssnc' and code == b'mden':
                    if pending is not None:
                        self.update_metadata(pending)
                    pending = None
                elif item_type == b'core' and code in keys:
                    value = base64.b64decode(payload).decode('utf-8', 'replace')
                    if pending is not None:
                        pending[keys[code]] = value
                    else:
                        self.update_metadata({keys[code]: value})


    def update_metadata(self, new_metadata):
        self.metadata.update(new_metadata)
        if self.DEBUG:
            print("metadata changed to: ", json.dumps(self.metadata,indent=2))
        airport_device = self.devices.get('airport')
        if airport_device != None:
            for key in self.metadata:
                airport_device.properties[key].update( self.metadata[key] )



    def unload(self):
        if self.DEBUG:
            print("Shutting down airport")
        self.running = False
        self.thread_should_stop.set()
        kill_process('shairport')
        kill_process('nqptp')
        if self.video_receiver != None:
            self.video_receiver.stop()
        

            
            
    def add_from_config(self):
        """get user configuration."""
        try:
            database = Database('airport')
            if not database.open():
                return

            config = database.load_config()
            database.close()
        except Exception as ex:
            print("caught error! Failed to open settings database: ", ex)

        if not config:
            print("Error loading config from database")
            return
        
        
        # Debugging
        try:
            if 'Debugging' in config:
                self.DEBUG = bool(config['Debugging'])
                
                if self.DEBUG:
                    print("Debugging is set to: " + str(self.DEBUG))
        
            if 'Video PIN' in config:
                self.video_pin = config['Video PIN'] # checked by the video receiver
                
        except Exception as ex:
            print("add_from_config: caught error loading preferences: " + str(ex))
            
        
        # Audio (for Shairport)
        #try:
        #    if 'Audio' in config:
        #        self.audio = bool(config['Audio'])
        #    else:
        #        print("Audio was not in config")
        #except Exception as ex:
        #    print("Audio config error:" + str(ex))

    
    def write_shairport_config(self, option=None):
        """Create shairport.conf from the default file. option is the audio control to use, if any."""
        with open(self.shairport_default_conf_path,'r') as f:
            filedata = f.read()
        
        replacements = [
            ('//	enabled = "yes";', '	enabled = "yes";'), # metadata
            ('//	include_cover_art = "yes";', '	include_cover_art = "no";'), # not used by this add-on
            ('//	pipe_name = "/tmp/shairport-sync-metadata";', '	pipe_name = "' + self.metadata_pipe_path + '";'),
        ]
        if option != None:
            replacements.append(('//	output_device = "default";', '	output_device = "plughw:CARD=' + str(option["simple_card_name"]) + ',DEV=' + str(option["device_id"]) + '";'))
            if option["control_name"] != 'none':
                replacements.append(('//	mixer_control_name = "PCM";', '	mixer_control_name = "' + str(option["control_name"]) + '";'))
        
        for original, replacement in replacements:
            if original not in filedata:
                print("Error, setting not found in default shairport config: " + original)
            filedata = filedata.replace(original,replacement)
        
        with open(self.shairport_conf_path,'w') as f:
            f.write(filedata)



    def set_state(self,new_state):
        if bool(new_state) != self.persistent_data['state']:
            self.persistent_data['state'] = bool(new_state)
            self.save_persistent_data()
            
            self.set_audio_output()
            
        if self.devices['airport'] != None:
            self.devices['airport'].properties['state'].update( bool(self.persistent_data['state']) )



    def set_screen(self,new_state):
        """Switch the wireless display on or off. This does not wait until it has started or stopped."""
        self.save_screen_state(bool(new_state))
        try:
            if self.video_receiver == None:
                if new_state:
                    print("Error: the wireless display is not available")
                    self.save_screen_state(False)
            elif new_state:
                self.video_receiver.start()
            else:
                self.video_receiver.stop(wait=False)
        except Exception as ex:
            print("Error switching wireless display: " + str(ex))


    def handle_screen_failure(self):
        """Called by the video receiver if it cannot start. It has already printed the reason."""
        self.save_screen_state(False)


    def save_screen_state(self,new_state):
        if new_state != self.persistent_data['screen']:
            self.persistent_data['screen'] = new_state
            self.save_persistent_data()
        airport_device = self.devices.get('airport')
        if airport_device != None:
            airport_device.properties['screen'].update(new_state)



    def set_audio_output(self, selection=None):
        if self.DEBUG:
            print("in set_audio_output.  Selection: ", selection)
            
        try:
            # Kill the old Shairport-sync server
            done = kill_process('shairport')
            done = kill_process('nqptp')
            
            selected_option = None
            if self.pipewire_enabled == False:
                if selection == None:
                    wanted_output = self.persistent_data.get('audio_output')
                else:
                    wanted_output = str(selection)
                if self.DEBUG:
                    print("Setting shairport selection to: " + str(wanted_output))
                
                # Get the latest audio controls
                self.audio_controls = get_audio_controls()
                if self.DEBUG:
                    print(self.audio_controls)
                
                for option in self.audio_controls:
                    if str(option['human_device_name']) == str(wanted_output):
                        selected_option = option
                        break
            
            try:
                self.write_shairport_config(selected_option)
            except Exception as ex:
                print("Error changing shairport settings file:" + str(ex))
            
            if selection != None and selected_option != None:
                # Set selection in persistence data
                self.persistent_data['audio_output'] = str(selection)
                self.save_persistent_data()
                
                try:
                    if self.devices['airport'] != None:
                        self.devices['airport'].properties['audio output'].update( str(selection) )
                except Exception as ex:
                    print("Error setting new audio output selection:" + str(ex))
        
        
            if self.persistent_data['state'] == True and self.bits == 64:
                #print("starting shairport")
                if self.DEBUG:
                    print("starting nqptp binary with command: ", self.nqptp_start_command)
                os.system(self.nqptp_start_command)
            
                if self.DEBUG:
                    print("starting shairport binary with command: ", self.shairport_start_command)
                os.system(self.shairport_start_command + " &") # run in the background, otherwise this blocks until shairport stops
                
        except Exception as ex:
            print("Error in set_audio_output: " + str(ex))
                
        
        

    def save_persistent_data(self):
        if self.DEBUG:
            print("Saving to persistence data store: " + str(self.persistent_data))

        try:
            if not os.path.isfile(self.persistence_file_path):
                os.system('touch ' + str(self.persistence_file_path))
                #open(self.persistence_file_path, 'a').close()
                if self.DEBUG:
                    print("Created an empty persistence file")
            else:
                if self.DEBUG:
                    print("Persistence file existed. Will try to save to it.")

            with open(self.persistence_file_path, 'w+') as f:
                #if self.DEBUG:
                #    print("saving: " + str(self.persistent_data))
                json.dump( self.persistent_data, f ) # open( self.persistence_file_path, 'w+' )
                if self.DEBUG:
                    print("saved persistent data")
                return True
            #self.previous_persistent_data = self.persistent_data.copy()

        except Exception as ex:
            print("caught error: could not store data in persistent store: " + str(ex) )
            return False



    def remove_thing(self, device_id):
        try:
            obj = self.get_device(device_id)
            self.handle_device_removed(obj)                     # Remove from device dictionary
            if self.DEBUG:
                print("User removed Airport device")
        except:
            print("Could not remove thing from devices")





#
# DEVICE
#

class AirportDevice(Device):
    """Airport device type."""

    def __init__(self, adapter, audio_output_list):
        """
        Initialize the object.
        adapter -- the Adapter managing this device
        """

        Device.__init__(self, adapter, 'airport')


        
        self._id = 'airport'
        self.id = 'airport'
        self.adapter = adapter
        self.DEBUG = self.adapter.DEBUG
        
        self._type.append("OnOffSwitch")
        
        self.name = 'Airport'
        self.title = 'Airport'
        self.description = 'Airport streaming'
        #self._type = ['MultiLevelSwitch']
        #self.connected = False
        
        self.audio_output_list = audio_output_list
        
        self.properties["state"] = AirportProperty(
                            self,
                            "state",
                            {
                                '@type': 'OnOffProperty',
                                'title': "State",
                                'type': 'boolean',
                                'readOnly': False,
                            },
                            bool(self.adapter.persistent_data['state']))
        
        self.properties["screen"] = AirportProperty(
                            self,
                            "screen",
                            {
                                'title': "Wireless display",
                                'type': 'boolean',
                                'readOnly': False,
                            },
                            bool(self.adapter.persistent_data['screen']))
                           

        
        for metadata_key in list(self.adapter.metadata.keys()):
            self.properties[metadata_key] = AirportProperty(
                                self,
                                metadata_key,
                                {
                                    'title': metadata_key.capitalize(),
                                    'type': 'string',
                                    'readOnly': True,
                                },
                                "")


        try:
            if self.adapter.pipewire_enabled == False and self.adapter.audio == True:
                self.properties["audio output"] = AirportProperty(
                                self,
                                "audio output",
                                {
                                    'label': "Audio-only output",
                                    'type': 'string',
                                    'enum': audio_output_list,
                                },
                                self.adapter.persistent_data['audio_output'])

        except Exception as ex:
            print("error adding properties: " + str(ex))

        if self.DEBUG:
            print("Airport thing has been created.")



#
# PROPERTY
#

class AirportProperty(Property):

    def __init__(self, device, name, description, value):
        Property.__init__(self, device, name, description)
        self.device = device
        self.name = name
        self.title = name
        self.description = description # dictionary
        self.value = value
        self.set_cached_value(value)
        self.device.notify_property_changed(self)


    def set_value(self, value):
        #print("property: set_value called for " + str(self.title))
        #print("property: set value to: " + str(value))
        try:
            if self.title == 'audio output':
                self.device.adapter.set_audio_output(str(value))
                #self.device.adapter.set_radio_state(True) # If the user changes the station, we also play it.
                #self.update(value)

            if self.title == 'state':
                self.device.adapter.set_state(bool(value))

            if self.title == 'screen':
                self.device.adapter.set_screen(bool(value))

            #if self.title == 'power':
            #    self.device.adapter.set_airport_state(bool(value))
                #self.update(value)

            #if self.title == 'volume':
            #    self.device.adapter.set_airport_volume(int(value))
                #self.update(value)

        except Exception as ex:
            print("set_value error: " + str(ex))



    def update(self, value):
        #print("property -> update")
        if value != self.value:
            self.value = value
            self.set_cached_value(value)
            self.device.notify_property_changed(self)







def get_audio_controls():

    audio_controls = []
    
    aplay_result = run_command('aplay -l') 
    if not aplay_result:
        return audio_controls
    lines = aplay_result.splitlines()
    for line in lines:
        if line.startswith( 'card ' ):
            
            try:
                #print(line)
                line_parts = line.split(',')
            
                line_a = line_parts[0]
                #print(line_a)
                line_b = line_parts[1]
                #print(line_b)
            except:
                continue
            
            # The numbers come from aplay itself, e.g. "card 1: Name [Full name], device 3: ..."
            card_match = re.match(r"card (\d+):", line_a)
            device_match = re.search(r"device (\d+):", line_b)
            if card_match == None or device_match == None:
                continue
            card_id = int(card_match.group(1))
            device_id = int(device_match.group(1))
            
            #print("device id = " + str(device_id))
            
            
            simple_card_name = re.findall(r"\:([^']+)\[", line_a)[0]
            simple_card_name = str(simple_card_name).strip()
            
            #print("simple card name = " + str(simple_card_name))
            
            full_card_name   = re.findall(r"\[([^']+)\]", line_a)[0]
            #print("full card name = " + str(full_card_name))
            
            full_device_name = re.findall(r"\[([^']+)\]", line_b)[0]
            #print("full device name = " + str(full_device_name))
            
            human_device_name = str(full_device_name)
            
            # Raspberry Pi 4
            human_device_name = human_device_name.replace("bcm2835 ALSA","Built-in headphone jack")
            human_device_name = human_device_name.replace("bcm2835 IEC958/HDMI1","Built-in video two")
            human_device_name = human_device_name.replace("bcm2835 IEC958/HDMI","Built-in video")
            
            # Raspberry Pi 3
            human_device_name = human_device_name.replace("bcm2835 Headphones","Built-in headphone jack")
            
            # ReSpeaker dual microphone pi hat
            human_device_name = human_device_name.replace("bcm2835-i2s-wm8960-hifi wm8960-hifi-0","ReSpeaker headphone jack")
            #print("human device name = " + human_device_name)
            
            
            # Use the first control that can change the playback volume, and ignore microphones
            control_name = 'none'
            amixer_result = run_command('amixer -c ' + str(card_id) + ' scontents')
            if amixer_result:
                candidate = 'none'
                for amixer_line in amixer_result.splitlines():
                    if amixer_line.startswith('Simple mixer control'):
                        names = re.findall(r"'([^']+)'", amixer_line)
                        candidate = names[0] if names else 'none'
                    elif 'Capabilities:' in amixer_line:
                        capabilities = amixer_line.split()
                        if ('pvolume' in capabilities or 'volume' in capabilities) and not candidate.lower().startswith('mic'):
                            control_name = candidate
                            break
            
            audio_controls.append({'card_id':card_id, 'device_id':device_id, 'simple_card_name':simple_card_name, 'full_card_name':str(full_card_name), 'full_device_name':str(full_device_name), 'human_device_name':str(human_device_name), 'control_name':str(control_name)}) # ,'controls':lines



    return audio_controls



def kill_process(target):
    try:
        run_command("sudo kill -9 $(ps aux | grep '" + str(target) + "' | grep -v 'grep --color=auto' | awk '{print $2}')")
        ##ps_aux_check = run_command('ps aux | grep ' + str(target))
        #os.system( "sudo killall " + str(target) )
        #print("kill_process: " + str(target) + " should now be stopped")
        return True
    except Exception as ex:
        print("kill_process: caught error stopping: " + str(target) + ": ", ex)
        return False
    


def run_command(cmd, timeout_seconds=20):
    try:
        
        p = subprocess.run(cmd, timeout=timeout_seconds, stdout=subprocess.PIPE, stderr=subprocess.PIPE, shell=True, universal_newlines=True)

        if p.returncode == 0:
            return p.stdout # + '\n' + "Command success" #.decode('utf-8')
            #yield("Command success")
        else:
            if p.stderr:
                return "Error: " + str(p.stderr)  + '\n' + "Command failed"   #.decode('utf-8'))

    except Exception as ex:
        print("caught error running command: "  + str(ex))
        