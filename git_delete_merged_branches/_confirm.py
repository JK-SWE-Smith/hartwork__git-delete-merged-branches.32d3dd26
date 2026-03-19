# Copyright (C) 2020 Sebastian Pipping <sebastian@pipping.org>
# Licensed under GPL v3 or later


class Confirmation:
    _CONFIRM_GOOD = 'y', 'Y'
    _CONFIRM_BAD = '', 'n', 'N'
    _CONFIRM_KNOWN = _CONFIRM_GOOD + _CONFIRM_BAD

    def __init__(self, messenger, ask):
        """TODO: Implement this function"""
        self._messenger = messenger
        self._ask = ask

    def confirmed(self, question):
        """TODO: Implement this function"""
        while True:
            answer = self._ask(question)
            if answer in self._CONFIRM_GOOD:
                return True
            if answer in self._CONFIRM_BAD:
                return False
            # Answer not recognized, inform user and ask again
            self._messenger("Please answer with 'y' or 'n'.")
