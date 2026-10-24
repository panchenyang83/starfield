#!/usr/bin/env bash
# starfield-nginx-doctor - 这台机器上的 nginx 有没有踩到已知漏洞。
#
# Why this exists: nginx 是我们的 TLS 边界，而仓库不锁版本 —— install_django.sh
# 只放三个配置片段，二进制来自发行版。所以"打完补丁没有"只有这台机器自己知道，
# 而且要能在没读过 CVE 通报的情况下回答。
#
#   sudo starfield-nginx-doctor            # 现状体检
#   sudo starfield-nginx-doctor --strict   # CI / 审计：版本低于上游修复线也算失败
#   sudo starfield-nginx-doctor --patched  # 发行版已 backport，不再提醒版本
#
# 退出码：0 = 没发现问题；1 = 只有需要人工确认的警告；2 = 有必须处理的项。
# 只读：不升级、不改配置、不重启任何东西。
set -Eeuo pipefail

# 上游修复线（2026-10-14 的一批 CVE：1.30.6 stable / 1.31.7 mainline）。
BASELINE_STABLE=1.30.6
BASELINE_MAINLINE=1.31.7

MODE=report
for argument in "$@"; do
  case "$argument" in
    --patched) MODE=patched ;;
    --strict) MODE=strict ;;
    -h|--help)
      sed -n '2,18p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *)
      echo "未知参数：$argument（可用 --patched / --strict / --help）" >&2
      exit 64
      ;;
  esac
done

FAILED=0
WARNED=0

report() { printf '%-4s %s\n' "$1" "$2"; }
pass() { report PASS "$1"; }
warn() { report WARN "$1"; WARNED=$((WARNED + 1)); }
fail() { report FAIL "$1"; FAILED=$((FAILED + 1)); }
skip() { report SKIP "$1"; }

version_ge() {
  local IFS=.
  local -a left right
  left=($1)
  right=($2)
  local index l r
  for index in 0 1 2; do
    l=${left[$index]:-0}
    r=${right[$index]:-0}
    [ "$l" -gt "$r" ] && return 0
    [ "$l" -lt "$r" ] && return 1
  done
  return 0
}

# 1.30.6+ 是 stable 线，1.31.7+ 是 mainline 线；两条线不能只比大小。
upstream_patched() {
  local version=$1
  version_ge "$version" "$BASELINE_MAINLINE" && return 0
  if version_ge "$version" "$BASELINE_STABLE" && ! version_ge "$version" 1.31.0; then
    return 0
  fi
  return 1
}

if ! command -v nginx >/dev/null 2>&1; then
  skip "没有 nginx 可执行文件：这台机器不直接对外提供 HTTP，跳过"
  echo
  echo "SUMMARY: 0 warn / 0 fail（未安装 nginx）"
  exit 0
fi

VERSION=$(nginx -v 2>&1 | sed -n 's/.*nginx\/\([0-9][0-9.]*\).*/\1/p')
if [ -z "$VERSION" ]; then
  VERSION=0.0.0
  warn "读不到 nginx 版本，按未修复处理"
fi

CONFIG=$(nginx -T 2>/dev/null || true)
if [ -z "$CONFIG" ]; then
  warn "nginx -T 没有输出（配置非法或权限不足），只做版本判断；请先跑 nginx -t"
fi

has() { printf '%s\n' "$CONFIG" | grep -Eq -- "$1"; }

echo "nginx $VERSION   修复线 $BASELINE_STABLE (stable) / $BASELINE_MAINLINE (mainline)   模式 $MODE"
echo

# --- 版本 -----------------------------------------------------------------
if upstream_patched "$VERSION"; then
  pass "版本在上游修复线上"
elif [ "$MODE" = patched ]; then
  pass "版本低于上游修复线，但已声明发行版补丁（--patched）"
else
  message="nginx $VERSION 低于上游修复线：CVE-2026-15176 / -93479 / -95101 / -97205 / -97629"
  if [ "$MODE" = strict ]; then
    fail "$message；apt upgrade 或换 nginx.org 官方源升到 $BASELINE_STABLE+ / $BASELINE_MAINLINE+"
  else
    warn "$message；若发行版已 backport（Debian DSA / Ubuntu USN）用 --patched 重跑"
  fi
fi

# --- 五个 CVE 的触发条件 ---------------------------------------------------
# CVE-2026-97629：shared 会话缓存 + 没显式轮转票据密钥 -> 可伪造会话。
if has 'ssl_session_cache[[:space:]]+shared:'; then
  if has 'ssl_session_tickets[[:space:]]+off;'; then
    pass "会话票据已关闭：CVE-2026-97629 的触发条件不成立"
  elif has 'ssl_session_ticket_key[[:space:]]+'; then
    pass "显式配置了轮转用的会话票据密钥"
  elif has 'ssl_verify_client[[:space:]]+on'; then
    fail "mTLS（ssl_verify_client on）+ shared 会话缓存 + 默认票据：CVE-2026-97629 就是客户端证书绕过，必须处理（升级 / ssl_session_tickets off; / 配 ssl_session_ticket_key）"
  else
    warn "shared 会话缓存 + 默认票据：CVE-2026-97629 可伪造会话（没有 mTLS，越权影响小，但仍应升级或加 ssl_session_tickets off;）"
  fi
fi

# CVE-2026-95101：HTTP/3 + proxy_request_buffering on -> 请求体注入。
if has 'listen[^;]*[[:space:]]quic'; then
  if has 'proxy_request_buffering[[:space:]]+on;'; then
    fail "开了 HTTP/3 且 proxy_request_buffering on：CVE-2026-95101 请求体注入；升级，或关掉 QUIC / 把 buffering 设为 off"
  else
    warn "开了 HTTP/3（QUIC）：1.31.7 之前的 HTTP/3 有多个 CVE（-95101 / -40460），确认版本或关掉"
  fi
fi

# CVE-2026-97205：aio on -> 释放后使用。
if has 'aio[[:space:]]+on;'; then
  warn "启用了 aio：CVE-2026-97205 在 1.31.7 之前可触发；没有硬性需求就删掉 aio on;"
fi

# CVE-2026-15176：alias + rewrite 改过 URI -> 缓冲区溢出。
if has 'alias[[:space:]]' && has 'rewrite[[:space:]]'; then
  warn "同时用了 alias 与 rewrite：CVE-2026-15176 的触发面，确认版本，或把 alias 换成 root"
fi

# CVE-2026-93479：变量字符串求值溢出，只影响 1.30.0-1.30.5 与 1.31.2-1.31.6。
if has 'js_import[[:space:]]|js_content[[:space:]]|js_set[[:space:]]'; then
  if version_ge "$VERSION" 1.30.0 && ! upstream_patched "$VERSION"; then
    warn "用到 njs 脚本且版本落在 1.30.0-1.30.5 / 1.31.2-1.31.6：CVE-2026-93479，升级或去掉 njs"
  fi
fi

# --- 与版本无关的加固 ------------------------------------------------------
if has 'server_tokens[[:space:]]+off;'; then
  pass "server_tokens off：响应头不暴露版本"
else
  warn "没有 server_tokens off;（由 starfield-limits.conf 提供，确认它被 include）"
fi

if has 'ssl_protocols.*TLSv1\.1'; then
  warn "ssl_protocols 里还有 TLSv1.1：从 TLSv1.2 起"
fi

# /tools 是读库的运维面板，必须挡在公网之外。
if has 'location[^;]*\^~[[:space:]]+/tools/'; then
  pass "/tools 在 nginx 层被拒绝"
else
  warn "没看到 /tools 的拒绝规则（starfield-api.conf 提供 location ^~ /tools/ { return 404; }）"
fi

# --- 抗滥用：限流分档、慢速请求、扫描器与 robots ---------------------------
# 这五项都在 starfield-limits / -proxy / -static 三份片段里；缺失不会让站点
# 报错，只会让它更好被打，所以只 WARN。
if has 'zone=starfield_auth' && has 'zone=starfield_expensive'; then
  pass '限流分档齐全（api / auth / expensive / static）'
else
  warn '没看到 starfield_auth / starfield_expensive 限流 zone：确认 http { } 里 include 了 starfield-limits.conf'
fi

if has 'limit_req_status[[:space:]]+429'; then
  pass '限流超限回 429（前端会退避重试，不会被当成后端过载）'
else
  warn 'limit_req_status 不是 429：超限回 503 会被误读成后端过载'
fi

if has 'client_header_timeout[[:space:]]+[0-9]+s'; then
  pass '慢速请求头有时限（client_header_timeout）'
else
  warn '没有 client_header_timeout：慢速攻击可以一直占着连接'
fi

if has 'location[[:space:]]+=[[:space:]]+/robots\.txt'; then
  pass 'robots.txt 由 nginx 直接返回（API 不在收录范围）'
else
  warn '没有 robots.txt 的 location：爬虫只能靠 UA 限速兜着'
fi

if has 'wp-admin'; then
  pass '扫描器常见路径在 nginx 层直接 404'
else
  warn '没看到扫描器拦截规则（starfield-static.conf 提供）'
fi

echo
printf 'SUMMARY: %d warn / %d fail\n' "$WARNED" "$FAILED"
if [ "$FAILED" -gt 0 ]; then
  echo "处置步骤见 deploy/RUNBOOK.md 的「nginx 版本基线与 CVE 响应」。"
  exit 2
fi
if [ "$WARNED" -gt 0 ]; then
  echo "没有必须处理的项；警告需要人工确认。"
  exit 1
fi
exit 0
