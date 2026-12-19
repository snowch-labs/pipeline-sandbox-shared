"""Fail closed if the GitHub environment or the approval for this run changes."""
import json
import os
import subprocess
import sys
from pathlib import Path

REPO = 'snowch-labs/pipeline-sandbox-shared'
ENVIRONMENT = 30863883682
OWNER = 147713


def api(path):
    return json.loads(subprocess.check_output(['gh', 'api', f'repos/{REPO}/{path}']))


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def verify(context, read=api):
    expected = dict(GITHUB_REPOSITORY=REPO, GITHUB_REPOSITORY_ID='1503704731',
                    GITHUB_EVENT_NAME='workflow_dispatch', GITHUB_REF='refs/heads/main',
                    GITHUB_RUN_ATTEMPT='1', RELEASE_REQUESTED='true')
    require(all(context.get(k) == v for k, v in expected.items()), 'Invalid release dispatch')
    require(read('commits/main')['sha'] == context['GITHUB_SHA'], 'main has moved')
    environment(read)
    approvals = read(f"actions/runs/{context['GITHUB_RUN_ID']}/approvals")
    states = [(a['state'], a['user']['id']) for a in approvals
              if any(e['id'] == ENVIRONMENT for e in a['environments'])]
    require(states == [('approved', OWNER)], 'No unique owner approval for this release run')


def environment(read=api):
    env = read('environments/release')
    require(env['id'] == ENVIRONMENT and env['can_admins_bypass'] is False,
            'Unexpected environment or administrator bypass enabled')
    require(env['deployment_branch_policy'] == dict(custom_branch_policies=True, protected_branches=False),
            'Custom branch policy required')
    policies = read('environments/release/deployment-branch-policies')
    require(policies['total_count'] == 1 and
            [(p['type'], p['name']) for p in policies['branch_policies']] == [('branch', 'main')],
            'Require main as the only deployment branch')
    reviewers = [r['reviewers'] for r in env['protection_rules'] if r['type'] == 'required_reviewers']
    require(len(reviewers) == 1 and
            [(r['type'], r['reviewer']['id']) for r in reviewers[0]] == [('User', OWNER)],
            'Require snowch as sole reviewer')


def authorize(context, read=api):
    verify(context, read)
    guard = Path(__file__).resolve().parents[2] / 'correspondence' / 'guard.py'
    result = subprocess.run([sys.executable, '-B', guard, '--publication'],
                            capture_output=True, text=True)
    require(result.returncode == 0, 'Licence gate blocked publication. ' + result.stderr.strip())


if __name__ == '__main__':
    authorize(os.environ)
