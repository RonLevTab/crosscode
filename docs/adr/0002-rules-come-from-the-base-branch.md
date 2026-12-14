# 2. A pull request is judged by the rules on its base branch

The one being checked is often a coding agent that can edit any file, including the rules.

Decision: rules are read from the base branch. A change that edits a rule document fails until a person adds the
`rules-ok` label, and the label counts only for the run its adding starts.

An agent holding a person's token could add the label too. Branch protection with a required human review is the real
lock.
