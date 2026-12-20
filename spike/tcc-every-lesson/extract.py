import json, re, sys
from pathlib import Path
ROOT = Path(sys.argv[1])
sys.path.insert(0, str(ROOT/'tests'))
from test_pilot import PilotParser
progs = []
def add(pid, src, expected=None, status=0, kind='example'):
    progs.append({'id': pid, 'kind': kind, 'source': src, 'expected': expected, 'status': status})
lessons = {}
for ch in ('first-program', 'values'):
    p = PilotParser(); p.feed((ROOT/'site/chapters'/ch/'index.html').read_text())
    for l in p.lessons:
        lessons[l['id']] = l
        add(l['id'], l['code'], l['expected'].strip() or None)
edits = json.loads((ROOT/'tests/try-it-edits.json').read_text())['edits']
n = {}
for e in edits:
    code = lessons[e['lesson']]['code']
    for a, b in e['replace']:
        assert code.count(a) == 1, (e, a); code = code.replace(a, b)
    n[e['lesson']] = n.get(e['lesson'], 0) + 1
    add(e['lesson'] + '/edit' + str(n[e['lesson']]), code, e['output'], e['status'], 'try-it')
battery = '#include <stdio.h>\n\nint main(void) {\n    printf("Battery: 45%%\\n");\n    printf("Charging\\n");\n    return 0;\n}\n'
biscuits = ('#include <stdio.h>\n\nint main(void) {\n    int biscuits = 10;\n    int children = 4;\n'
 '    printf("Each child gets %d biscuits.\\n", biscuits / children);\n'
 '    printf("%d are left over.\\n", biscuits % children);\n'
 '    printf("Exact share: %.1f\\n", (double)biscuits / children);\n    return 0;\n}\n')
add('first-program-task/solution', battery, 'Battery: 45%\nCharging', 0, 'task')
add('values-task/solution', biscuits, 'Each child gets 2 biscuits.\n2 are left over.\nExact share: 2.5', 0, 'task')
add('values-task/variant14', biscuits.replace('= 10;', '= 14;'), 'Each child gets 3 biscuits.\n2 are left over.\nExact share: 3.5', 0, 'task')
home = re.search(r'<textarea id="code"[^>]*>(.*?)</textarea>', (ROOT/'site/index.html').read_text(), re.S).group(1)
import html as H; home = H.unescape(home)
add('home', home, 'North'); add('home/south', home.replace('North', 'South'), 'South', 0, 'try-it')
json.dump(progs, open(sys.argv[2], 'w'), indent=1)
for p in progs: print(p['id'], p['kind'], repr(p['expected']), p['status'])
