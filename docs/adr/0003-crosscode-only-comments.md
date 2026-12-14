# 3. CrossCode comments; it never changes code

Decision: CrossCode posts a review that shows where the two sides do not match, notes it on the changed line, and sets
the check's result. It does not say which side to change: the person who knows what was meant decides. It does not
commit, push, merge or run anything from the repository. After three failed rounds it asks for a person.
