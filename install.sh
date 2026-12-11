# 安装 agent-auto-test 到 CodeBuddy
#   bash ./install.sh                  → ~/.codebuddy/skills/agent-auto-test
#   bash ./install.sh --project <dir>  → <dir>/.codebuddy/skills/agent-auto-test
#   bash ./install.sh --force          → 覆盖已存在
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/agent-auto-test"
FORCE=0
DEST_ROOT="${HOME}/.codebuddy/skills"

while [ $# -gt 0 ]; do
  case "$1" in
    --project) DEST_ROOT="$2/.codebuddy/skills"; shift 2 ;;
    --force)   FORCE=1; shift ;;
    *) echo "未知参数：$1" >&2; exit 2 ;;
  esac
done

DEST="${DEST_ROOT}/agent-auto-test"

[ -f "${SRC}/SKILL.md" ] || { echo "找不到 ${SRC}/SKILL.md，请在仓库根目录运行" >&2; exit 2; }

if [ -e "${DEST}" ] && [ "${FORCE}" -ne 1 ]; then
  echo "已存在：${DEST}" >&2
  echo "确认要覆盖请加 --force" >&2
  exit 1
fi

mkdir -p "${DEST_ROOT}"
if [ "${FORCE}" -eq 1 ] && [ -e "${DEST}" ]; then
  rm -rf "${DEST}"
fi
cp -R "${SRC}" "${DEST}"

echo "已安装：${DEST}"
echo "自检：  node $(pwd)/tools/verify-skill.mjs"
echo "试一下：node \"${DEST}/bin/aat.mjs\" doctor --json   # 未实现时会提示走手工兜底"
