# 3. Crosscheck comments; it never changes code

Decision: Crosscheck posts a review, with one-click suggestions where GitHub can apply them, and sets the check's result.
It does not commit, push, merge or run anything from the repository. The agent or person that opened the change acts on
the review. After three failed rounds it asks for a person.
