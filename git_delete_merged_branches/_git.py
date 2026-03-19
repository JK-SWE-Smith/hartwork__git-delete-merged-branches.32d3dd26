# Copyright (C) 2020 Sebastian Pipping <sebastian@pipping.org>
# Licensed under GPL v3 or later

import os
import subprocess
from collections import OrderedDict

from ._metadata import APP


class GitException(Exception):
    pass


class CheckoutFailed(GitException):
    pass


class PullFailed(GitException):
    pass


class MergeBaseFailed(GitException):
    pass


class Git:
    _GIT = 'git'
    _GIT_ENCODING = 'utf-8'
    _APP_EMAIL = f'{APP}@localhost'
    _ARBITRARY_FIXED_DATETIME = '2005-12-21T00:00:00+00:00'
    _COMMIT_ENVIRON = {'GIT_AUTHOR_DATE': _ARBITRARY_FIXED_DATETIME,
        'GIT_AUTHOR_EMAIL': _APP_EMAIL, 'GIT_AUTHOR_NAME': APP,
        'GIT_COMMITTER_DATE': _ARBITRARY_FIXED_DATETIME,
        'GIT_COMMITTER_EMAIL': _APP_EMAIL, 'GIT_COMMITTER_NAME': APP}

    def __init__(self, messenger, pretend, verbose, work_dir=None):
        self._messenger = messenger
        self._pretend = pretend
        self._verbose = verbose
        self._work_dir = work_dir

    @property
    def pretend(self):
        return self._pretend

    def _wrap_subprocess(self, subprocess_function, argv, is_write,
        pretend_result, env):
        if self._pretend:
            if self._verbose:
                self._messenger.info(' '.join(argv))
            return pretend_result
        
        if env is not None:
            full_env = os.environ.copy()
            full_env.update(env)
            env = full_env
        
        return subprocess_function(argv, cwd=self._work_dir, env=env)

    def _subprocess_check_output(self, argv, is_write, env=None):
        return self._wrap_subprocess(
            subprocess.check_output,
            argv,
            is_write,
            b'',
            env
        )

    def _subprocess_check_call(self, argv, is_write, env=None):
        return self._wrap_subprocess(
            subprocess.check_call,
            argv,
            is_write,
            None,
            env
        )

    @classmethod
    def _output_bytes_to_lines(cls, output_bytes) ->list[str]:
        return output_bytes.decode(cls._GIT_ENCODING).splitlines()

    def extract_git_config(self):
        argv = [self._GIT, 'config', '--list']
        output = self._subprocess_check_output(argv, is_write=False)
        return self._output_bytes_to_lines(output)

    def find_remotes(self):
        argv = [self._GIT, 'remote', '-v']
        output = self._subprocess_check_output(argv, is_write=False)
        return self._output_bytes_to_lines(output)

    def _find_branches(self, extra_argv=None, strip_left: int=2) ->list[str]:
        argv = [self._GIT, 'branch']
        if extra_argv:
            argv.extend(extra_argv)
        output = self._subprocess_check_output(argv, is_write=False)
        lines = self._output_bytes_to_lines(output)
        return [line[strip_left:] for line in lines]

    def find_local_branches(self) ->list[str]:
        return self._find_branches(extra_argv=['-a'])

    def find_all_branch_refs(self) ->list[str]:
        argv = [self._GIT, 'for-each-ref', '--format', '%(refname)', 'refs/heads/', 'refs/remotes/']
        output = self._subprocess_check_output(argv, is_write=False)
        return self._output_bytes_to_lines(output)

    def find_all_branch_names(self) ->set[str]:
        argv = [self._GIT, 'branch', '-a']
        output = self._subprocess_check_output(argv, is_write=False)
        lines = self._output_bytes_to_lines(output)
        branch_names = set()
        for line in lines:
            name = line[2:]  # Remove "* " or "  " prefix
            if name and not name.startswith('(detached'):
                branch_names.add(name)
        return branch_names

    def find_remote_branches_at(self, remote_name) ->list[str]:
        argv = [self._GIT, 'branch', '-r', '--list', f'{remote_name}/*']
        output = self._subprocess_check_output(argv, is_write=False)
        return self._output_bytes_to_lines(output)

    def find_current_branch(self) ->(str | None):
        argv = [self._GIT, 'rev-parse', '--abbrev-ref', 'HEAD']
        output = self._subprocess_check_output(argv, is_write=False)
        lines = self._output_bytes_to_lines(output)
        if lines:
            branch = lines[0]
            if branch == 'HEAD':
                return None
            return branch
        return None

    def find_working_tree_branches(self) ->list[str | None]:
        branch = self.find_current_branch()
        return [branch]

    def has_detached_heads(self) ->bool:
        argv = [self._GIT, 'branch', '-a']
        output = self._subprocess_check_output(argv, is_write=False)
        lines = self._output_bytes_to_lines(output)
        for line in lines:
            if '(detached' in line:
                return True
        return False

    def _get_merged_branches_for(self, target_branch: str, remote: bool):
        if remote:
            argv = [self._GIT, 'branch', '-r', '--merged', target_branch]
        else:
            argv = [self._GIT, 'branch', '--merged', target_branch]
        output = self._subprocess_check_output(argv, is_write=False)
        return self._output_bytes_to_lines(output)

    def find_merged_local_branches_for(self, branch_name):
        return self._get_merged_branches_for(branch_name, remote=False)

    def find_merged_remote_branches_for(self, remote_name, branch_name):
        return self._get_merged_branches_for(f'{remote_name}/{branch_name}', remote=True)

    def delete_local_branches(self, branch_names, force=False):
        if not branch_names:
            return
        force_flag = '-D' if force else '-d'
        argv = [self._GIT, 'branch', force_flag]
        argv.extend(branch_names)
        self._subprocess_check_call(argv, is_write=True)

    def delete_remote_branches(self, branch_names, remote_name):
        if not branch_names:
            return
        argv = [self._GIT, 'push', '--delete', remote_name]
        argv.extend(branch_names)
        self._subprocess_check_call(argv, is_write=True)

    def set_config(self, key, value):
        argv = [self._GIT, 'config', key, value]
        self._subprocess_check_call(argv, is_write=True)

    def update_and_prune_remote(self, remote_name: str) ->None:
        argv = [self._GIT, 'remote', 'update', remote_name, '--prune']
        self._subprocess_check_call(argv, is_write=True)

    def checkout(self, committish: str) ->None:
        argv = [self._GIT, 'checkout', committish]
        self._subprocess_check_call(argv, is_write=True)

    def pull_ff_only(self) ->None:
        argv = [self._GIT, 'pull', '--ff-only']
        self._subprocess_check_call(argv, is_write=True)

    def _has_changes(self, extra_argv: (list[str] | None)=None) ->bool:
        argv = [self._GIT, 'status', '--porcelain']
        if extra_argv:
            argv.extend(extra_argv)
        output = self._subprocess_check_output(argv, is_write=False)
        return bool(output.strip())

    def has_staged_changes(self) ->bool:
        return self._has_changes(extra_argv=['--staged'])

    def has_uncommitted_changes(self) ->bool:
        return self._has_changes()

    def cherry(self, target_branch, topic_branch) ->list[str]:
        argv = [self._GIT, 'cherry', target_branch, topic_branch]
        output = self._subprocess_check_output(argv, is_write=False)
        return self._output_bytes_to_lines(output)

    def has_unpushed_commits_on(self, branch, with_regard_to):
        argv = [self._GIT, 'log', f'{branch}..{with_regard_to}', '--oneline']
        try:
            output = self._subprocess_check_output(argv, is_write=False)
            return bool(output.strip())
        except subprocess.CalledProcessError:
            return False

    def commit_tree(self, message: str, parent_committish: str, tree: str
        ) ->str:
        env = self._COMMIT_ENVIRON
        argv = [self._GIT, 'commit-tree', tree, '-m', message, '-p', parent_committish]
        output = self._subprocess_check_output(argv, is_write=True, env=env)
        lines = self._output_bytes_to_lines(output)
        return lines[0]

    def merge_base(self, target_branch, topic_branch) ->str:
        argv = [self._GIT, 'merge-base', target_branch, topic_branch]
        output = self._subprocess_check_output(argv, is_write=False)
        lines = self._output_bytes_to_lines(output)
        return lines[0]
