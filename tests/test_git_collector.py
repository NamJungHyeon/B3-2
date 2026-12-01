import os
import unittest

from gitgen import git_collector
from tests.helpers import git, make_repo, write


class ParseStatusTest(unittest.TestCase):
    def test_parse(self):
        branch, files = git_collector.parse_status("## feat/x...origin/feat/x [ahead 1]\n M a.py\n?? b.py\nR  c.py -> d.py\n")
        self.assertEqual(branch, "feat/x")
        self.assertEqual([f.path for f in files], ["a.py", "b.py", "d.py"])

    def test_no_commits_branch(self):
        branch, _ = git_collector.parse_status("## No commits yet on main\n")
        self.assertEqual(branch, "main")


class CollectTest(unittest.TestCase):
    def setUp(self):
        self.repo = make_repo()
        self.cwd = os.getcwd()
        os.chdir(self.repo)

    def tearDown(self):
        os.chdir(self.cwd)

    def test_clean_repo_is_empty(self):
        self.assertTrue(git_collector.collect_for_commit().is_empty())

    def test_working_tree_and_untracked(self):
        write(self.repo, "app.py", "def hello():\n    return 'hello'\n")
        write(self.repo, "new.py", "x = 1\n")
        changes = git_collector.collect_for_commit()
        self.assertIn("app.py", changes.diff)
        self.assertIn("new.py", changes.diff)
        self.assertTrue(changes.notes)  # git add 안내

    def test_staged_only_when_staged(self):
        write(self.repo, "app.py", "changed\n")
        write(self.repo, "other.py", "y = 2\n")
        git(self.repo, "add", "app.py")
        changes = git_collector.collect_for_commit()
        self.assertTrue(changes.source.startswith("staged"))
        self.assertNotIn("other.py", changes.diff)
        self.assertEqual([f.path for f in changes.files], ["app.py"])

    def test_pr_branch_diff(self):
        git(self.repo, "checkout", "-q", "-b", "feature/x")
        write(self.repo, "feature.py", "print('f')\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-q", "-m", "feat")
        changes = git_collector.collect_for_pr("main")
        self.assertEqual(changes.branch, "feature/x")
        self.assertIn("feature.py", changes.diff)
        self.assertIn("feature.py", [f.path for f in changes.files])

    def test_not_root_raises(self):
        os.makedirs("sub", exist_ok=True)
        os.chdir("sub")
        with self.assertRaises(git_collector.GitError):
            git_collector.ensure_repo_root()


if __name__ == "__main__":
    unittest.main()
