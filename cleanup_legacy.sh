#!/usr/bin/env bash
# Moves files the current VitaGuard no longer uses into _legacy/ (nothing is deleted).
# Run once from the project folder:   bash cleanup_legacy.sh
# Check the app still works, then delete _legacy/ yourself if you don't need it.
set -u
cd "$(dirname "$0")"

LEGACY="_legacy"
mkdir -p "$LEGACY" "$LEGACY/frontend-unused" "docs/figures"

move() {  # move <path> <destination-folder>  (never overwrites)
  if [ -e "$1" ]; then
    mv -n "$1" "$2/" && echo "  moved  $1  ->  $2/"
  fi
}

echo "Old Streamlit app and first ML pipeline:"
move app.py "$LEGACY"
move train_model.py "$LEGACY"
move model.pkl "$LEGACY"
move models "$LEGACY"                 # 46 MB old model (backend uses backend/models/)
move preprocessing "$LEGACY"
move results "$LEGACY"
move dataset "$LEGACY"
move requirements.txt "$LEGACY"       # old root requirements (backend has its own)
move .streamlit "$LEGACY"
move vitaguard_advanced_patient_dataset.csv "$LEGACY"
move vitaguard_doctor_dataset.csv "$LEGACY"
move pyrightconfig.json "$LEGACY"

echo "Old firmware (v1 sent °F and froze without a MAX30102):"
move firmware/vitaguard_esp32.ino "$LEGACY"

echo "Dashboard files that are no longer used:"
move frontend/src/components/common/ECGWaveform.tsx "$LEGACY/frontend-unused"
move frontend/src/components/common/DeviceConnectionIndicator.tsx "$LEGACY/frontend-unused"
move frontend/src/components/modals/WebSocketSettingsModal.tsx "$LEGACY/frontend-unused"
move frontend/src/services/websocket.ts "$LEGACY/frontend-unused"
move frontend/src/services/storage.ts "$LEGACY/frontend-unused"
move frontend/dist "$LEGACY/frontend-unused"
move frontend/bun.lock "$LEGACY/frontend-unused"

echo "Unpacked copy from Claude (already merged into this folder):"
move "Claude outputs" "$LEGACY"

echo "Paper figures -> docs/figures/:"
for f in *.png *.jpg; do
  [ -e "$f" ] || continue
  [ "$f" = "logo.png" ] && continue
  move "$f" docs/figures
done

echo
echo "Done. Anything that existed already in the destination was left in place (mv -n)."
echo "Start the app (./start.sh) and check it works; then you can delete $LEGACY/."
