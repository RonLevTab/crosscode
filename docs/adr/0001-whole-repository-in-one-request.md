# 1. The whole repository goes into one request

A rule in a document can be broken, or made out of date, by code far from anything a change touches. Retrieval picks
passages by resemblance to a question, and there is no question here: the point is to find what nobody thought to ask.

Decision: every check sends all rule documents and all code together. There is no chunking, ranking or summarising. A
repository too large for one request fails with a message saying so.

`--scope changed` exists only as the baseline the evaluation compares against.
