#!/bin/bash
# usage: run_own.sh "<windows path of .gts>" [full|deck]
#   Opens the file in its own GTS NX process, starts Analysis > Perform, then
#   full: waits for the solver that GTS NX started for THIS model;  deck: stops that solver at once (deck is written).
#   Only ever touches the GTS NX process it started and the solver whose command line names this model.
cd "$(dirname "$0")"; mode=${2:-full}
# NOTE: gw.py reads imptest/pid.txt beside it. Copy gw.py and this script to a folder of your own first, so that two
# sessions never share one pid file (a shared file makes one session close the other session's GTS NX instance).
stem=$(basename "$1" .gts)
old=$(cat imptest/pid.txt 2>/dev/null | tr -d '\r\n ')
if [ -n "$old" ] && tasklist //FI "PID eq $old" | grep -q NXGTmain; then taskkill //PID $old //F > /dev/null; sleep 2; fi
powershell -NoProfile -Command "\$p = Start-Process -FilePath 'C:\Program Files\midas\GTS NX\NXGTmain.exe' -ArgumentList ('\"' + '$1' + '\"') -PassThru; \$p.Id | Out-File -Encoding ascii imptest\pid.txt"
for i in $(seq 1 60); do sleep 3; o=$(python gw.py show 2>&1 | grep "^TOP"); if echo "$o" | grep -q "GTS NX - \[\|#32770"; then break; fi; done
echo "$o" | cut -c1-110
if echo "$o" | grep -q "#32770"; then echo "DIALOG on open"; python gw.py show; exit 1; fi
sleep 8
python gw.py cmd 32851 4 > /dev/null
python -c "
import gw
d=[t for t in gw.dialogs() if gw.text(t,100)=='GTS NX Solver'][0]
ok=[k for k in gw.kids(d) if gw.u.GetDlgCtrlID(k)==1 and gw.text(k,20)=='OK'][0]
gw.click(ok); print('analysis started')
"
spid=""
for i in $(seq 1 60); do
  sleep 2
  spid=$(powershell -NoProfile -Command "Get-CimInstance Win32_Process -Filter \"Name='MecSolver.exe'\" | Where-Object { \$_.CommandLine -like '*$stem*' } | Select-Object -First 1 -ExpandProperty ProcessId" | tr -d '\r\n ')
  if [ -n "$spid" ]; then break; fi
done
echo "own solver pid: $spid"
if [ -n "$spid" ]; then
  if [ "$mode" = "deck" ]; then sleep 1; taskkill //PID $spid //F > /dev/null; echo "stopped own solver (deck mode)";
  else for i in $(seq 1 3000); do if ! tasklist //FI "PID eq $spid" | grep -q -i MecSolver; then break; fi; sleep 2; done; fi
fi
sleep 3
new=$(cat imptest/pid.txt | tr -d '\r\n ')
taskkill //PID $new //F > /dev/null; echo "closed own GTS NX instance $new"
