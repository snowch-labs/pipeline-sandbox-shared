# SANDBOX SPIKE. Writes the generated test programs for the TinyCC timing test.
import json, sys

def func(i):
    return (f"static unsigned int step{i}(unsigned int x) {{\n"
            f"    unsigned int s = x * {i % 97 + 3}u + {i}u;\n"
            f"    for (int k = 0; k < {i % 7 + 3}; k++) {{\n"
            f"        s = s * 1103515245u + 12345u + (unsigned int)k;\n"
            f"        if (s % 3u == 0u) s ^= 0x5bd1e995u;\n"
            f"    }}\n"
            f"    double d = (double)(s % 1000u) / {i % 5 + 2}.0;\n"
            f"    return s + (unsigned int)d;\n"
            f"}}\n\n")

def program(n):
    body = ''.join(func(i) for i in range(n))
    calls = ''.join(f"    acc = step{i}(acc);\n" for i in range(n))
    return ("#include <stdio.h>\n#include <stdbool.h>\n#include <limits.h>\n\n" + body +
            "int main(void) {\n    unsigned int acc = 1u;\n" + calls +
            "    bool odd = acc % 2u == 1u;\n"
            "    printf(\"%u %d %.3f %c\\n\", acc, odd, (double)acc / UINT_MAX, 'A' + (int)(acc % 26u));\n"
            "    return 0;\n}\n")

def sized(lines=None, size=None):
    n = 1
    while True:
        text = program(n + 1)
        if (lines and text.count('\n') > lines) or (size and len(text) > size):
            return program(n)
        n += 1

dense = '#include <stdio.h>\n\nint main(void) {\n'
i = 0
while len(dense) < 47000:
    dense += '    printf("Line ' + str(i).zfill(5) + ' of a long program.\\n");\n'
    i += 1
dense += '    return 0;\n}\n'
compute = ('#include <stdio.h>\n\nint main(void) {\n    unsigned int count = 0;\n'
           '    for (unsigned int n = 2; n < 60000; n++) {\n        bool_t: ;\n'
           '        int prime = 1;\n        for (unsigned int d = 2; d * d <= n; d++)\n'
           '            if (n % d == 0) { prime = 0; break; }\n        count += prime;\n    }\n'
           '    double sum = 0.0;\n    for (int k = 1; k <= 2000000; k++) sum += 1.0 / ((double)k * k);\n'
           '    printf("%u %.6f\\n", count, sum);\n    return 0;\n}\n').replace('        bool_t: ;\n', '')
out = [
    {'id': 'big/200-lines', 'kind': 'big', 'source': sized(lines=200)},
    {'id': 'big/1000-lines', 'kind': 'big', 'source': sized(lines=1000)},
    {'id': 'big/40KB', 'kind': 'big', 'source': sized(size=40000)},
    {'id': 'big/dense-47KB-printf', 'kind': 'big', 'source': dense},
    {'id': 'big/compute', 'kind': 'big', 'source': compute},
]
for p in out:
    p.update(expected=None, status=0)
    print(p['id'], p['source'].count('\n'), 'lines', len(p['source'].encode()), 'bytes', file=sys.stderr)
json.dump(out, open(sys.argv[1], 'w'), indent=1)
