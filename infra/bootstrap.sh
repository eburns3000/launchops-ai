#!/usr/bin/env bash
# One-time setup, run in AWS CloudShell. Creates roles, an artifact bucket and three empty secrets. Changes nothing that exists.
set -euo pipefail
REPO="${1:-eburns3000/launchops-ai}"; REGION="${AWS_REGION:-us-east-1}"; export AWS_REGION="$REGION" AWS_PAGER=""
cd "$(dirname "$0")"
echo "Account $(aws sts get-caller-identity --query Account --output text), region $REGION, repository $REPO"
info="$(curl -fsS "https://api.github.com/repos/$REPO")" || { echo "Create the public GitHub repository $REPO first."; exit 1; }
owner_id="$(jq -r .owner.id <<<"$info")"; repo_id="$(jq -r .id <<<"$info")"; name="$(jq -r .full_name <<<"$info")"
new="repo:${name%%/*}@${owner_id}/${name##*/}@${repo_id}"; old="repo:${name}"
# Require an isolated account. Existing live resources must not share this execution boundary.
[[ "${ISOLATED_SANDBOX:-}" == yes ]] || { echo "Set ISOLATED_SANDBOX=yes only after confirming this is a dedicated sandbox AWS account."; exit 1; }
if aws cloudformation describe-stacks --stack-name sentinelops >/dev/null 2>&1; then
  echo "Refusing: this account contains the existing SentinelOps stack."; exit 1
fi
live="isolatedsandbox"
provider="$(aws iam list-open-id-connect-providers --query "OpenIDConnectProviderList[?contains(Arn,'token.actions.githubusercontent.com')].Arn" --output text)"
mine="$(aws cloudformation describe-stack-resource --stack-name launchops-bootstrap --logical-resource-id GitHub --query StackResourceDetail.PhysicalResourceId --output text 2>/dev/null || true)"
[[ -n "$mine" && "$mine" == "$provider" ]] && provider=""   # created by an earlier run of this script
echo "GitHub names allowed: $new and $old"; echo "Dedicated sandbox asserted; live stack must not exist in this account."
read -rp "Create the setup stack now? [y/N] " yes; [[ "$yes" == [yY] ]] || { echo "Nothing was created."; exit 0; }
aws cloudformation deploy --stack-name launchops-bootstrap --template-file bootstrap.yaml --capabilities CAPABILITY_NAMED_IAM --no-fail-on-empty-changeset \
  --parameter-overrides "GitHubSubjectPrefixes=$new,$old" "LiveApiId=$live" "ExistingProvider=$provider"
echo "Done. Next: add the three secret values in Secrets Manager (see docs/setup.md)."
