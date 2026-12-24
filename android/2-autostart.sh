#!/system/bin/sh
# STEP 2: start PhoneNVR when the phone boots (Magisk service.d) and stop Android from killing it.
#   sh /data/local/phonenvr/2-autostart.sh          enable
#   sh /data/local/phonenvr/2-autostart.sh remove   disable
set -e
export PATH=/system/bin:/system/xbin:$PATH
HOOK=/data/adb/service.d/phonenvr.sh
[ "$(id -u)" = 0 ] || { echo "Root is required (run 'su' first)"; exit 1; }
if [ "$1" = remove ]; then
  rm -f /data/adb/service.d/phonenvr.sh
  echo phonenvr > /sys/power/wake_unlock
  echo "Autostart removed"; exit 0
fi

mkdir -p /data/adb/service.d
cat > $HOOK <<'EOF'
#!/system/bin/sh
until [ "$(getprop sys.boot_completed)" = 1 ]; do sleep 5; done
sleep 30
# keep the CPU awake so recording never stops
echo phonenvr > /sys/power/wake_lock
# Android 12+: no limit of 32 child processes
device_config set_sync_disabled_for_tests persistent
device_config put activity_manager max_phantom_processes 2147483647
sh /data/local/phonenvr/ubuntu.sh 'pnvr start' > /data/local/phonenvr/boot.log 2>&1
EOF
chmod 755 $HOOK
echo phonenvr > /sys/power/wake_lock
device_config set_sync_disabled_for_tests persistent
device_config put activity_manager max_phantom_processes 2147483647
echo "Done: $HOOK. Reboot the phone, wait a minute and open http://<phone-ip>:8090"
