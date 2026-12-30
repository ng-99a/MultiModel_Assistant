# Kaggle hosting review

Reviewed: 2026-12-29

Sources checked:

- [Kaggle Terms of Use](https://www.kaggle.com/terms)
- [Kaggle Notebooks documentation](https://www.kaggle.com/docs/notebooks)

The official pages were reachable, but their substantive content was rendered dynamically and was not present
in the retrieved page text. I could not verify an explicit allowance or prohibition for keeping a notebook
running as a tunnel-backed private inference endpoint. Account-specific accelerator availability and remaining
weekly GPU quota also require checking in the Kaggle account.

**Conclusion:** platform approval is unverified. Per the project owner's decision, the host lifecycle and
failure behavior may be developed and tested experimentally with fake servers, but this repository does not
claim that Kaggle permits this use. Do not launch a real Kaggle inference endpoint until the current rules and
account limits have been checked directly. No Kaggle API credential was read and no notebook was launched for
this review.

The local usage log records observed host start/stop events and the requested runtime window. It is not
Kaggle's official quota meter; abrupt platform termination may leave runtime incomplete in the local log.
