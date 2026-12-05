"""Static regression checks for the explicit release contract."""
from pathlib import Path
import unittest


class ReleaseWorkflowTests(unittest.TestCase):
    def test_no_automatic_release_and_sha_gates(self):
        workflow = (Path(__file__).parents[1] / '.github/workflows/deploy-mcp-noauth.yml').read_text()
        self.assertIn('  workflow_dispatch:', workflow)
        self.assertNotIn('  push:', workflow)
        self.assertIn("github.ref == 'refs/heads/plugin-submission-draft' && inputs.confirm_deploy", workflow)
        self.assertIn('TARGET_SHA: ${{ inputs.approved_sha }}', workflow)
        self.assertIn('DISPATCH_SHA: ${{ github.sha }}', workflow)
        self.assertIn('[[ "$TARGET_SHA" =~ ^[0-9a-f]{40}$ ]]', workflow)
        self.assertIn('[[ "$TARGET_SHA" == "$DISPATCH_SHA" ]]', workflow)
        self.assertIn('[[ "$TARGET_SHA" == "$expected" ]]', workflow)
        self.assertLess(workflow.index('Verify approved publication SHA'), workflow.index('Deploy pinned no-auth release'))
        self.assertIn('environment: trainbrain-production', workflow)
        self.assertIn('cancel-in-progress: false', workflow)
        self.assertIn('trainbrain-deploy $TARGET_SHA', workflow)
