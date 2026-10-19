import re, sys, subprocess, os, json
# Локальный рендер артборда без рантайма: helmet → head, тело x-dc как есть, картинки серыми плашками
src, out = sys.argv[1], sys.argv[2]
h = open(src).read()
helmet = re.search(r'<helmet>(.*?)</helmet>', h, re.S).group(1)
body = re.search(r'</helmet>(.*?)</x-dc>', h, re.S).group(1)
bm = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'blobmap.json')))
body = re.sub(r'/_blob/([0-9a-f]{32})', lambda m: ('file://' + bm[m.group(1)]) if m.group(1) in bm else m.group(0), body)
body = body.replace('src="img/', 'src="file://' + os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'feedreal') + '/')
body = body.replace('src="mood/', 'src="file://' + os.path.join(os.path.dirname(os.path.abspath(src)), 'mood') + '/')
body = re.sub(r'<dc-import[^>]*></dc-import>', '<div style="position:absolute;inset:0;background:#888"></div>', body)
page = f'<!doctype html><html><head><meta charset="utf-8">{helmet}<style>img{{background:#c9b8bf}}</style></head><body style="margin:0">{body}</body></html>'
tmp = os.path.abspath(out + '.html'); open(tmp, 'w').write(page)
subprocess.run(['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', '--headless=new', '--disable-gpu', '--hide-scrollbars',
                '--window-size=' + os.environ.get('WS', '390,844'), f'--screenshot={os.path.abspath(out)}', 'file://' + tmp], capture_output=True, timeout=60)
print(out, os.path.exists(out))
