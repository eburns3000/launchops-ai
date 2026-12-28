#!/usr/bin/env bash
# Run in the sandbox account's CloudShell, after bootstrap.sh. Asks for each key without showing it and stores it encrypted in AWS.
# Press Enter to skip one. Safe to run again. Nothing is printed, logged or put on a command line.
set -euo pipefail
export AWS_REGION="${AWS_REGION:-us-east-1}" AWS_PAGER=""
aws cloudformation describe-stacks --stack-name launchops-bootstrap >/dev/null 2>&1 || { echo "Run bootstrap.sh in this account first."; exit 1; }
umask 077; tmp="$(mktemp)"; trap 'rm -f "$tmp"' EXIT
ask() { read -rsp "$1 (hidden, Enter to skip): " REPLY; echo; REPLY="$(tr -d '[:space:]' <<<"$REPLY")"; [[ -n "$REPLY" ]]; }
save() { aws secretsmanager put-secret-value --secret-id "$1" --secret-string "file://$tmp" >/dev/null && echo "  Saved $1"; }

if ask "1 of 4. Claude key for LaunchOps"; then jq -Rnc '{key: input}' <<<"$REPLY" > "$tmp"; save launchops/claude; fi
if ask "2 of 4. Claude key for the SentinelOps test copy"; then
  printf %s "$REPLY" > "$tmp"
  aws ssm put-parameter --name launchops-sentinelops-test-anthropic-api-key --type SecureString --overwrite --value "file://$tmp" >/dev/null && echo "  Saved the test copy's key"
fi
if ask "3 of 4. GitHub token"; then jq -Rnc '{token: input}' <<<"$REPLY" > "$tmp"; save launchops/github; fi
read -rp "4 of 4. Jira account email (Enter to skip): " email
if [[ -n "$email" ]] && ask "        Jira API token"; then { echo "$email"; echo "$REPLY"; } | jq -Rnc '{email: input, token: input}' > "$tmp"; save launchops/jira; fi
unset REPLY; echo "Done. You can close this window."
