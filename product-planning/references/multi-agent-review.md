# Independent review before presentation

For each new or changed draft, run two fresh, read-only CLI sessions in parallel. Give both the same saved draft, relevant upstream decisions or excerpts, and the stage's [exit criteria](document-guide.md). Give each its own question from the table. Omit author identity, chat history, prior critiques, and progress notes. Collect the responses separately. Only the author edits the artifacts.

Use Codex for technical review and the team's chosen Claude or Gemini for UX. If both UX providers are configured and there is no preference, favor the family that did not draft the artifact. On a reported quota limit, try the other configured UX provider once with the same input. One working UX provider is sufficient.

Run [review.py](../scripts/review.py) from the product project, using the script path inside the installed skill. Pass the saved draft first, followed by any relevant text excerpts, mockup assets, or DOM and interaction observations. For a mockup, pass `mockups/index.html` first, then `board.html` as context. For a joint document 3 and mockup review, also pass the updated document 3 as context.

```sh
skill_dir="$HOME/.agents/skills/product-planning"  # use your installed skill directory
python3 "$skill_dir/scripts/review.py" documentations/1_product_requirements_documentation.md documentations/0_one_pager.md --ux claude
```

Choose `--ux gemini` for Gemini CLI or `--ux agy:<gemini-model-id>` for Antigravity. When both families are configured, pass `--ux` twice in preference order. Each role gets 120 seconds including fallback, adjustable with `--timeout`. The script reads the draft once and uses the routing table below to send each reviewer its question. Results are printed by role.

| Stage | Lead | UX question | Technical question |
| --- | --- | --- | --- |
| `0_one_pager.md` | UX | Why would the first user switch from their current workaround? | Do the platform, MVP boundary, and success signal agree? |
| `1_product_requirements_documentation.md` | UX | Which MVP requirement has the weakest link to the user's problem? | Can each FR's acceptance criteria distinguish success from failure? |
| `2_user_stories.md` | UX | Can the actor reach their goal after an interruption? | Do the FRs map to testable stories, including relevant failure paths? |
| `3_screen_list_and_user_flows.md` | UX | Can the user find their next action at each step? | Are SC entry, exit, and recovery paths consistent with their stories? |
| `mockups/index.html` | Codex | Can the user complete the main journey on the target device? | Compare SC anchors and expected states with the rendered DOM and observed interactions. |
| `4_techspec.md` | Codex | Does the design deliver the experience in the approved mockup? | Do inputs, outputs, errors, and data rules agree across interfaces? |
| `5_frontend_architecture.md` | Codex | Does feedback and recovery match the approved UI? | Who owns each screen state, and which contract changes it? |
| `6_backend_architecture.md` | Codex | What does the user see after denial, deletion, or retry? | Where are the required permissions and data invariants enforced? |
| `implementation_plan.md` | Codex | Which task first delivers a usable end-to-end outcome? | Can each MVP requirement be traced to a task and an observable check? |

Ask the lead for at most two findings and the other reviewer for one. Zero is valid. For each finding request **P0/P1/P2, CLAIM, GROUND**. Ground the claim in a quote or ID, a conflicting contract, or an action with expected and observed results. P0 blocks the stage's exit, P1 affects a concrete scenario, and P2 is an optional improvement. For deeper inspection, narrow the question to the affected contract or journey. For mockups use the [browser inspection](mockup-review.md#inspect-before-presenting) already performed and identify any unverified behavior.

Exit code 1 means a requested review failed. Keep any successful result and rerun the same command with `--only ux` or `--only technical` for the missing role while inputs are unchanged. If a draft or its context changed during review, run both roles against the new inputs. If a reviewer remains unavailable, keep the artifact in draft and identify the missing review in the existing resume point. Once both reviews are in, the author checks the evidence, applies supported fixes, and asks about unresolved product choices before presenting. Recheck any materially changed contract or flow with both reviewers.

For an explicit batch, review each changed document before the combined presentation. When both document 3 and a mockup revision change, give both to the same reviewer pair in one pass. Follow the existing [review gates](../SKILL.md#review-gates) for separate acceptance and bookkeeping exceptions. The presented content sets the revision, and the user's acceptance determines when to record its fingerprint. Preserve prior confirmations on resume.
