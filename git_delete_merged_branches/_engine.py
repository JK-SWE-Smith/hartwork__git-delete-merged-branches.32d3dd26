# Copyright (C) 2020 Sebastian Pipping <sebastian@pipping.org>
# Licensed under GPL v3 or later

import os
import re
from functools import partial, reduce
from operator import and_
from subprocess import CalledProcessError

from ._git import CheckoutFailed, MergeBaseFailed, PullFailed
from ._metadata import APP


class _DmbException(Exception):
    pass


class _GitRepositoryWithoutBranches(_DmbException):
    """
    Exception for the time between "git init" and the first "git commit"
    where "git branch" will tell us that there are no branches
    """

    def __init__(self):
        super().__init__("This Git repository does not have any branches.")


class _NoSuchBranchException(_DmbException):
    def __init__(self, branch_name):
        super().__init__(f"There is no branch {branch_name!r}.")


class _NoSuchRemoteException(_DmbException):
    def __init__(self, remote_name):
        super().__init__(f"There is no remote {remote_name!r}.")


class _TooFewOptionsAvailable(_DmbException):
    pass


class _ZeroMergeTargetsException(_DmbException):
    def __init__(self):
        super().__init__("One or more existing target branch is required.")


class _InvalidRegexPattern(_DmbException):
    def __init__(self, pattern):
        super().__init__(
            f'Pattern "{pattern}" is not well-formed regular expression syntax '
            '(with regard to Python module "re").'
        )


class _CannotDryRunConfigurationError(_DmbException):
    def __init__(self, force_reconfiguration):
        message = (
            "Arguments --configure and --dry-run are not compatible."
            if force_reconfiguration
            else f"{APP}' need for configuration and argument --dry-run are not compatible."
        )
        super().__init__(message)


class DeleteMergedBranches:
    _CONFIG_KEY_CONFIGURED = 'delete-merged-branches.configured'
    _CONFIG_VALUE_CONFIGURED = '5.0.0+'
    _CONFIG_VALUE_TRUE = 'true'
    _PATTERN_REMOTE_ENABLED = '^remote\\.(?P<name>[^ ]+)\\.dmb-enabled$'
    _PATTERN_BRANCH_EXCLUDED = '^branch\\.(?P<name>[^ ]+)\\.dmb-excluded$'
    _PATTERN_BRANCH_REQUIRED = '^branch\\.(?P<name>[^ ]+)\\.dmb-required$'
    _FORMAT_REMOTE_ENABLED = 'remote.{name}.dmb-enabled'
    _FORMAT_BRANCH_EXCLUDED = 'branch.{name}.dmb-excluded'
    _FORMAT_BRANCH_REQUIRED = 'branch.{name}.dmb-required'

    def __init__(self, git, messenger, confirmation, selector, effort_level):
        self._git = git
        self._messenger = messenger
        self._confirmation = confirmation
        self._selector = selector
        self._effort_level = effort_level

    def _interactively_edit_list(self, description, valid_names, old_names,
        format, min_selection_count) ->set[str]:
        return self._selector.interactively_edit_list(
            description, valid_names, old_names, format, min_selection_count
        )

    def _configure_required_branches(self, git_config) ->set[str]:
        required_branches = self.find_required_branches(git_config)
        if not required_branches:
            all_branches = self._git.get_local_branches()
            required_branches = self._interactively_edit_list(
                'required branches',
                all_branches,
                set(),
                self._FORMAT_BRANCH_REQUIRED,
                min_selection_count=1,
            )
            for branch in required_branches:
                self._git.config_set(
                    self._FORMAT_BRANCH_REQUIRED.format(name=branch),
                    self._CONFIG_VALUE_TRUE
                )
        return required_branches

    def _configure_excluded_branches(self, git_config,
        new_required_branches: set[str]):
        excluded_branches = self.find_excluded_branches(git_config)
        all_branches = self._git.get_local_branches() | self._git.get_remote_branches()
        available_branches = all_branches - new_required_branches
        new_excluded = self._interactively_edit_list(
            'excluded branches',
            available_branches,
            excluded_branches,
            self._FORMAT_BRANCH_EXCLUDED,
            min_selection_count=0,
        )
        for branch in new_excluded - excluded_branches:
            self._git.config_set(
                self._FORMAT_BRANCH_EXCLUDED.format(name=branch),
                self._CONFIG_VALUE_TRUE
            )
        for branch in excluded_branches - new_excluded:
            self._git.config_unset(
                self._FORMAT_BRANCH_EXCLUDED.format(name=branch)
            )
        return new_excluded

    def _configure_enabled_remotes(self, git_config):
        enabled_remotes = self.find_enabled_remotes(git_config)
        all_remotes = self._git.get_remotes()
        new_enabled = self._interactively_edit_list(
            'enabled remotes',
            all_remotes,
            enabled_remotes,
            self._FORMAT_REMOTE_ENABLED,
            min_selection_count=0,
        )
        for remote in new_enabled - enabled_remotes:
            self._git.config_set(
                self._FORMAT_REMOTE_ENABLED.format(name=remote),
                self._CONFIG_VALUE_TRUE
            )
        for remote in enabled_remotes - new_enabled:
            self._git.config_unset(
                self._FORMAT_REMOTE_ENABLED.format(name=remote)
            )
        return new_enabled

    def _configure(self, git_config):
        self._configure_required_branches(git_config)
        self._configure_excluded_branches(git_config, set())
        self._configure_enabled_remotes(git_config)
        self._git.config_set(
            self._CONFIG_KEY_CONFIGURED,
            self._CONFIG_VALUE_CONFIGURED
        )

    @classmethod
    def _is_configured(cls, git_config):
        configured_version = git_config.get(cls._CONFIG_KEY_CONFIGURED)
        if configured_version is None:
            return False
        return configured_version == cls._CONFIG_VALUE_CONFIGURED

    def ensure_configured(self, force_reconfiguration):
        git_config = self._git.get_config()
        if self._is_configured(git_config) and not force_reconfiguration:
            return
        
        if force_reconfiguration and self._is_configured(git_config):
            self._configure(git_config)
            return
        
        if not self._is_configured(git_config):
            self._configure(git_config)

    @classmethod
    def _filter_git_config(cls, git_config, pattern):
        compiled_pattern = re.compile(pattern)
        result = set()
        for key in git_config:
            match = compiled_pattern.match(key)
            if match:
                result.add(match.group('name'))
        return result

    @classmethod
    def find_excluded_branches(cls, git_config):
        return cls._filter_git_config(git_config, cls._PATTERN_BRANCH_EXCLUDED)

    @classmethod
    def find_required_branches(cls, git_config):
        return cls._filter_git_config(git_config, cls._PATTERN_BRANCH_REQUIRED)

    @classmethod
    def find_enabled_remotes(cls, git_config):
        return cls._filter_git_config(git_config, cls._PATTERN_REMOTE_ENABLED)

    def _find_branches_merged_using_git_branch_merged(self,
        required_target_branches, remote_name: (str | None)) ->set[str]:
        if remote_name:
            all_branches = self._git.get_remote_branches(remote_name)
        else:
            all_branches = self._git.get_local_branches()
        
        merged_branches = set()
        for branch in all_branches:
            for target in required_target_branches:
                if self._git.is_merged_into(branch, target):
                    merged_branches.add(branch)
                    break
        
        return merged_branches

    def _has_been_squash_merged_into(self, target_branch, topic_branch) ->bool:
        """
        Tries to detect a squashed merge, i.e. where a single commit
        on the target branch pulls in the sum of all commits
        between the common merge base commit and the tip of the topic branch.

        The implementation creates a temporary squashed copy of those commits
        and then asks ``git cherry`` if that squashed commit has an equivalent
        on the target branch.
        """
        try:
            squashed_commit = self._git.create_squashed_commit(topic_branch)
            if squashed_commit is None:
                return False
            return self._git.cherry_has_commit(target_branch, squashed_commit)
        except CalledProcessError:
            return False

    def _find_branches_merged_using_git_cherry(self,
        required_target_branches, candidate_branches) ->set[str]:
        merged_branches = set()
        for branch in candidate_branches:
            all_merged = True
            for target in required_target_branches:
                if not self._git.is_merged_into(branch, target):
                    if not self._has_been_squash_merged_into(target, branch):
                        all_merged = False
                        break
            if all_merged:
                merged_branches.add(branch)
        return merged_branches

    def _find_branches_merged_to_all_targets_for_single_remote(self,
        required_target_branches, excluded_branches: set[str], remote_name:
        (str | None)) ->tuple[set[str], set[str]]:
        if self._effort_level >= 2:
            candidate_branches = self._find_branches_merged_using_git_branch_merged(
                required_target_branches, remote_name
            )
            merged_branches = self._find_branches_merged_using_git_cherry(
                required_target_branches, candidate_branches
            )
        else:
            merged_branches = self._find_branches_merged_using_git_branch_merged(
                required_target_branches, remote_name
            )
        
        merged_branches -= excluded_branches
        return merged_branches, set()

    def _report_branches_as_deleted(self, branch_names: set[str],
        remote_name: str=None):
        for branch in branch_names:
            if remote_name:
                self._messenger.info(f"Deleted branch {branch} from {remote_name}")
            else:
                self._messenger.info(f"Deleted branch {branch}")

    def _delete_local_merged_branches_for(self, required_target_branches,
        excluded_branches):
        merged_branches, _ = self._find_branches_merged_to_all_targets_for_single_remote(
            required_target_branches, excluded_branches, None
        )
        
        if not merged_branches:
            self._messenger.info("No local branches to delete.")
            return
        
        if not self._confirmation.confirm_deletion(merged_branches, None):
            self._messenger.info("Deletion cancelled by user.")
            return
        
        for branch in merged_branches:
            self._git.delete_branch(branch)
        
        self._report_branches_as_deleted(merged_branches, None)

    def _delete_remote_merged_branches_for(self, required_target_branches,
        excluded_branches, remote_name, all_branch_refs: set[str]):
        merged_branches, _ = self._find_branches_merged_to_all_targets_for_single_remote(
            required_target_branches, excluded_branches, remote_name
        )
        
        if not merged_branches:
            self._messenger.info(f"No remote branches on {remote_name} to delete.")
            return
        
        if not self._confirmation.confirm_deletion(merged_branches, remote_name):
            self._messenger.info("Deletion cancelled by user.")
            return
        
        for branch in merged_branches:
            self._git.delete_remote_branch(remote_name, branch)
        
        self._report_branches_as_deleted(merged_branches, remote_name)

    def refresh_remotes(self, enabled_remotes):
        for remote in enabled_remotes:
            try:
                self._git.fetch(remote)
            except CalledProcessError as e:
                self._messenger.warning(f"Failed to fetch from {remote}: {e}")

    def detect_stale_remotes(self, enabled_remotes, required_target_branches):
        stale_remotes = []
        for remote in enabled_remotes:
            remote_branches = self._git.get_remote_branches(remote)
            has_tracking = False
            for branch in remote_branches:
                if branch in required_target_branches:
                    has_tracking = True
                    break
            if not has_tracking:
                stale_remotes.append(remote)
        return stale_remotes

    def refresh_target_branches(self, required_target_branches):
        for branch in required_target_branches:
            try:
                self._git.fetch_branch(branch)
            except CalledProcessError as e:
                self._messenger.warning(f"Failed to fetch branch {branch}: {e}")

    def delete_merged_branches(self, required_target_branches,
        excluded_branches, enabled_remotes):
        self._delete_local_merged_branches_for(
            required_target_branches, excluded_branches
        )
        
        for remote in enabled_remotes:
            all_branch_refs = self._git.get_remote_branches(remote)
            self._delete_remote_merged_branches_for(
                required_target_branches, excluded_branches, remote, all_branch_refs
            )

    def determine_excluded_branches(self, git_config: dict,
        excluded_branches: list[str], included_branches_patterns: list[str]
        ) ->set[str]:
        result = set(excluded_branches)
        
        configured_excluded = self.find_excluded_branches(git_config)
        result |= configured_excluded
        
        for pattern in included_branches_patterns:
            try:
                compiled = re.compile(pattern)
            except re.error as e:
                raise _InvalidRegexPattern(pattern)
            
            all_branches = self._git.get_local_branches() | self._git.get_remote_branches()
            for branch in all_branches:
                if compiled.match(branch):
                    result.add(branch)
        
        return result

    def determine_required_target_branches(self, git_config: dict,
        required_target_branches: list[str]):
        result = set(required_target_branches)
        
        configured_required = self.find_required_branches(git_config)
        result |= configured_required
        
        if not result:
            raise _ZeroMergeTargetsException()
        
        return result

    def determine_enabled_remotes(self, git_config: dict, enabled_remotes:
        list[str]):
        result = set(enabled_remotes)
        
        configured_enabled = self.find_enabled_remotes(git_config)
        result |= configured_enabled
        
        return result
