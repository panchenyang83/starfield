"""Add the API include only to the existing Starfield HTTPS virtual host."""
import argparse
from pathlib import Path
import re

INCLUDE = 'include /etc/nginx/snippets/starfield-api.conf;'
TOKEN = re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|\#[^\n]*|[{};]|[^\s{};\#]+')


def configure(source):
    tokens = [m for m in TOKEN.finditer(source) if not m[0].startswith('#')]
    candidates = []
    for i, match in enumerate(tokens[:-1]):
        if match[0] != 'server' or tokens[i + 1][0] != '{':
            continue
        depth, directives, current, locations = 1, [], [], []
        end = None
        for token in tokens[i + 2:]:
            value = token[0]
            if value == '{':
                if depth == 1 and current and current[0] == 'location':
                    locations.append(current[:])
                depth += 1
                current = []
            elif value == '}':
                depth -= 1
                if depth == 0:
                    end = token.start()
                    break
                current = []
            elif value == ';':
                if depth == 1:
                    directives.append(current[:])
                current = []
            elif depth == 1:
                current.append(value)
        if end is None:
            raise ValueError('Nginx 配置括号不完整，已停止修改。')
        names = [d[1:] for d in directives if d and d[0] == 'server_name']
        listens = [d[1] for d in directives if len(d) > 1 and d[0] == 'listen']
        if not any('star.wmmath.xin' in name for name in names):
            continue
        if not any(port == '443' or port.endswith(':443') for port in listens):
            continue
        if any(name != 'star.wmmath.xin' for group in names for name in group):
            raise ValueError('星屿与其他域名共用 HTTPS server，需先分开，已停止修改。')
        if any('/api' in part for location in locations for part in location[1:]):
            raise ValueError('已存在自定义 /api 配置，请先核对，已停止修改。')
        includes = [d for d in directives if d == ['include', '/etc/nginx/snippets/starfield-api.conf']]
        candidates.append((end, bool(includes)))
    if len(candidates) != 1:
        raise ValueError('必须恰好找到一个 star.wmmath.xin HTTPS server，已停止修改。')
    end, exists = candidates[0]
    return source if exists else source[:end] + '\n    ' + INCLUDE + '\n' + source[end:]


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('source', type=Path)
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    args.destination.write_text(configure(args.source.read_text(encoding='utf-8')), encoding='utf-8')
