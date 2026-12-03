#!/usr/bin/env bash
# ============================================================================
# git-route.sh —— GitHub 通道自检与择优（Windows Git Bash / Linux 通用）
#
# 背景：github.com:443 在国内被稳定封锁（非抽风），但 api.github.com 直连可通、
#       github.com:22 (SSH) 可通。三条路各自可用性随时段波动，靠人脑记必然踩坑。
#       本脚本实测四条通道，输出当前最优走法，避免"每次都现推"。
#
# 用法：
#   ./git-route.sh              # 自检并打印推荐
#   ./git-route.sh --apply      # 自检后把最优通道写进 git 全局配置
#   ./git-route.sh --quiet      # 只输出结论一行（供其他脚本调用）
#
# 退出码：0 = 至少一条 HTTPS/SSH 通道可用于 git 推送；1 = 全部不可用
# ============================================================================

set -uo pipefail

PROXY_CANDIDATES=(
  "http://192.168.10.11:7890"
  "http://127.0.0.1:7890"
)
TIMEOUT=8
QUIET=0
APPLY=0

for a in "$@"; do
  case "$a" in
    --apply) APPLY=1 ;;
    --quiet) QUIET=1 ;;
    -h|--help) sed -n '2,20p' "$0"; exit 0 ;;
  esac
done

say() { [ "$QUIET" -eq 0 ] && echo "$@"; return 0; }

# 测一条 HTTPS 通道：返回 "http_code time_total"
probe_https() {
  local url="$1" proxy="${2:-}"
  local args=(-s -m "$TIMEOUT" -o /dev/null -w '%{http_code} %{time_total}')
  [ -n "$proxy" ] && args+=(-x "$proxy")
  curl "${args[@]}" "$url" 2>/dev/null || echo "000 0"
}

# 测 TCP 端口是否可连
probe_tcp() {
  local host="$1" port="$2"
  timeout 6 bash -c "cat < /dev/null > /dev/tcp/$host/$port" 2>/dev/null
}

say "════════ GitHub 通道自检 ════════"

# ---------- ① API 直连（决定能否用 gh / Git Data API 绕行）----------
read -r API_CODE API_T < <(probe_https "https://api.github.com/")
API_OK=0; [ "$API_CODE" = "200" ] && API_OK=1

# ---------- ② 网页直连（决定 git over HTTPS 是否可行）----------
read -r WEB_CODE WEB_T < <(probe_https "https://github.com/")
WEB_OK=0; [ "$WEB_CODE" = "200" ] && WEB_OK=1

# ---------- ③ SSH 22 端口 ----------
SSH_OK=0
probe_tcp github.com 22 && SSH_OK=1

# ---------- ④ 逐个代理探测 ----------
BEST_PROXY=""
BEST_T=999999
PROXY_LINES=()
for p in "${PROXY_CANDIDATES[@]}"; do
  read -r code t < <(probe_https "https://github.com/" "$p")
  ok=0; [ "$code" = "200" ] && ok=1
  PROXY_LINES+=("$(printf '  %-32s %s  %6ss  %s' "$p" "$code" "${t%.*}" "$([ $ok -eq 1 ] && echo '✅' || echo '❌')")")
  if [ $ok -eq 1 ]; then
    ti=${t%%.*}; [ -z "$ti" ] && ti=99
    if [ "$ti" -lt "$BEST_T" ] 2>/dev/null; then BEST_T=$ti; BEST_PROXY="$p"; fi
  fi
done

say ""
say "① api.github.com  直连    ${API_CODE}  ${API_T%.*}s  $([ $API_OK -eq 1 ] && echo '✅' || echo '❌')"
say "② github.com:443  直连    ${WEB_CODE}  ${WEB_T%.*}s  $([ $WEB_OK -eq 1 ] && echo '✅' || echo '❌')"
say "③ github.com:22   SSH     $([ $SSH_OK -eq 1 ] && echo '可达 ✅' || echo '不可达 ❌')"
say "④ 代理探测"
for l in "${PROXY_LINES[@]}"; do say "$l"; done

# ---------- 判定与推荐 ----------
say ""
say "════════ 推荐走法 ════════"

ROUTE=""
WEB_T_INT=${WEB_T%%.*}; case "$WEB_T_INT" in ''|*[!0-9]*) WEB_T_INT=99 ;; esac

if [ -n "$BEST_PROXY" ] && [ "$BEST_T" -le 5 ]; then
  ROUTE="https-proxy"
  say "主路：HTTPS + 代理 ${BEST_PROXY}（${BEST_T}s）"
  say "  git 全局已可用；若某仓库有本地 http.proxy 覆盖，先清掉："
  say "    git config --local --unset http.proxy && git config --local --unset https.proxy"
elif [ "$WEB_OK" -eq 1 ] && [ "$WEB_T_INT" -le 10 ]; then
  ROUTE="https-direct"
  say "主路：HTTPS 直连（${WEB_T} 秒）—— 慢但能用"
elif [ "$SSH_OK" -eq 1 ]; then
  ROUTE="ssh"
  say "主路：SSH（22 端口可达，不受 443 封锁影响）"
  say "  需先注册本机公钥到 GitHub，并把 remote 改为："
  say "    git remote set-url origin git@github.com:<OWNER>/<REPO>.git"
else
  say "❌ 所有 HTTPS 通道与 SSH 均不可用"
fi

if [ "$API_OK" -eq 1 ]; then
  say ""
  say "绕行：api.github.com 直连可用 → 即使 git push 全挂，也能走 Git Data API 提交"
  say "    gh api repos/<OWNER>/<REPO>/git/blobs   （建 blob）"
  say "    gh api repos/<OWNER>/<REPO>/git/trees   （建 tree）"
  say "    gh api repos/<OWNER>/<REPO>/git/commits （建 commit）"
  say "    gh api -X PATCH repos/<OWNER>/<REPO>/git/refs/heads/master （移 ref）"
fi

# ---------- 防误判：区分 rate limit 与真拦截 ----------
if [ "$API_OK" -eq 0 ] && [ -n "$BEST_PROXY" ]; then
  say ""
  say "⚠️ api.github.com 直连失败，但代理可访问 github.com。"
  say "   注意区分「速率限制 403」与「网络拦截」——两者都表现为访问失败："
  say "   curl -s -x ${BEST_PROXY} https://api.github.com/rate_limit"
  say "   无 token 60 次/小时且共享出口 IP；有 token 5000 次/小时。"
fi

# ---------- 可选：写进 git 全局 ----------
if [ "$APPLY" -eq 1 ] && [ -n "$BEST_PROXY" ]; then
  # 只对 github.com 生效，不用全站 http.proxy ——
  # 全站代理会让 Gitee / 内网 git 也绕道，代理一挂全盘皆挂。
  git config --global "http.https://github.com/.proxy" "$BEST_PROXY"
  git config --global "http.https://api.github.com/.proxy" "$BEST_PROXY"
  say ""
  say "已写入 git 全局（仅 github.com 生效，不影响其他站点）："
  say "  http.https://github.com/.proxy      = $BEST_PROXY"
  say "  http.https://api.github.com/.proxy  = $BEST_PROXY"
fi

if [ "$QUIET" -eq 1 ]; then
  # --quiet：只吐一行可被程序消费的结论
  echo "${ROUTE:-none}${BEST_PROXY:+ $BEST_PROXY}"
fi

[ "$ROUTE" = "" ] && exit 1
exit 0
