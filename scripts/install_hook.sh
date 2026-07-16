#!/bin/bash
# pre-commit 훅 설치 — clone마다 1회 실행 (훅은 git으로 동기화되지 않음)
set -e
cd "$(git rev-parse --show-toplevel)"
cat > .git/hooks/pre-commit <<'EOF'
#!/bin/bash
exec python3 scripts/precommit_scan.py
EOF
chmod +x .git/hooks/pre-commit
echo "✓ pre-commit 훅 설치 완료"
