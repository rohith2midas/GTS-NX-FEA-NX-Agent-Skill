#!/bin/bash
# usage: run_analysis.sh <windows path of .gts>   -- opens it in its own GTS NX process, runs the analysis, closes that process
cd "$(dirname "$0")"; mkdir -p imptest; touch imptest/pid.txt
old=$(cat imptest/pid.txt | tr -d '\r\n ')
if [ -n "$old" ] && tasklist //FI "PID eq $old" | grep -q NXGTmain; then taskkill //PID $old //F > /dev/null; sleep 2; fi
powershell -NoProfile -Command "\$p = Start-Process -FilePath 'C:\Program Files\midas\GTS NX\NXGTmain.exe' -ArgumentList ('\"' + '$1' + '\"') -PassThru; \$p.Id | Out-File -Encoding ascii imptest\pid.txt"
for i in $(seq 1 40); do sleep 3; o=$(python gw.py show 2>&1 | grep "^TOP"); if echo "$o" | grep -q "GTS NX - \[\|#32770"; then break; fi; done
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
for i in $(seq 1 20); do sleep 3; if tasklist | grep -q -i MecSolver; then break; fi; done
for i in $(seq 1 280); do if ! tasklist | grep -q -i MecSolver; then break; fi; sleep 2; done
sleep 3
new=$(cat imptest/pid.txt | tr -d '\r\n ')
taskkill //PID $new //F > /dev/null; echo "closed scratch instance $new"
