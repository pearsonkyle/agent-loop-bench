# Mo translator MCP study

The [translator](https://pearsonkyle.github.io/learn-chinese-for-free/me/ai) needs a model that finishes a conversation, calls the right tools and stops when evidence runs out. We tested the original deployed decoders on all twelve mock MCP tasks with a restricted version of the reference harness. These results are separate from the Agent Loop Index coding leaderboard.

| Original IQ4_XS baseline | Solved | Any loop | Stuck | Unfinished | Calls | Completion tokens | Median seconds |
|---|---:|---:|---:|---:|---:|---:|---:|
| [LFM3 Omni 2B](lfm-release.json) | 6/12 | 1 | 1 | 1 | 51 | 2,236 | 17.45 |
| [Gemma 4 E2B](gemma-release.json) | 7/12 | 0 | 0 | 0 | 31 | 1,133 | 9.95 |

LFM got stuck on the database join. Both models submitted unsupported counts on the stalled cursor and missed the paging control. Gemma stopped before recovering from a temporary rate limit. A zero loop count alone does not show task success.

Each run used one greedy sample per task, seed 42, thinking disabled, one slot, 12 turns, up to 384 generated tokens per reply and a 32,768-token server context. The tasks did not fill that context. Other training jobs shared the Mac during these runs, so latency is descriptive. A single sample cannot estimate a production failure rate.

The harness exposes the mock MCP tools and a writer restricted to answer.txt. It retains the reference loop, signed state checks and trajectory detectors. The model cannot issue shell commands. Use the same Python environment and llama-server build for both models. Run from the repository root with Python 3.11 or later.

```sh
export PYTHONPATH="$PWD/src"
export LLAMA_SERVER=/path/to/llama-server
study=studies/mo-translator
python3 "$study/run.py" "$BASELINE_GGUF" out/base
python3 "$study/run.py" "$CANDIDATE_GGUF" out/new
python3 "$study/compare.py" out/base out/new > out/paired.json
```

The comparison rejects mismatched harnesses and incomplete results. A candidate must retain each solved task, finish all tasks, avoid malformed calls and show no detected loops. Review the remaining wrong answers, token use and latency before deployment. No task transcripts enter the preference data.

## Published Gemma practical preview v2

[Preview v2](https://huggingface.co/pearsonkyle/gemma4-e2b-translator-iq4-xs-gguf/tree/8b30e587c3a92cf931df04f4eb389668f2daa552) is the exact retained IQ4_XS checkpoint with a pilot importance matrix. Full calibration is pending. Each paired raw MCP suite uses twelve tasks per language, a seed-42 greedy sample and the same pinned runtime and protocol as its original baseline. The English cases repeat across the two suites; count them once when summarizing.

| Language | Stock solved | Preview solved | Detected preview loops | Tool calls, stock → preview |
|---|---:|---:|---:|---:|
| English | 7/12 | 6/12 | 0 | 31 → 32 |
| Simplified Mandarin | 8/12 | 9/12 | 0 | 31 → 32 |
| Cantonese | 6/12 | 7/12 | 0 | 30 → 33 |

The English duplicate-tracker task regressed. The Cantonese rejected tracker update repeated its write attempt; this is recorded separately from the loop classifier. The preview was released for the guarded study app, which independently passed all twelve website workflows and improved short translation acceptance from 67/120 to 73/120. The raw benchmark does not establish reliable behavior in an arbitrary agent harness. [Paired benchmark record](gemma-practical-preview-v2.json) · [Exact app evaluation and limitations](https://huggingface.co/pearsonkyle/gemma4-e2b-translator-iq4-xs-gguf/blob/8b30e587c3a92cf931df04f4eb389668f2daa552/qualification.json).

## Early preference trials

The first trial used partial supervised checkpoints (48/1,526 LFM windows and 52/1,526 Gemma windows), then one epoch on 356 synthetic preference pairs. These are exploratory IQ4_XS decoders with the original short calibration. They are excluded from the production catalog.

| Trial | Solved | Any loop | Stuck | Calls vs stock | Completion tokens vs stock |
|---|---:|---:|---:|---:|---:|
| [LFM trial](lfm-early-dpo.json) | 6/12 | 1 | 1 | 53 vs 51 | 2,319 vs 2,236 |
| [Gemma trial](gemma-early-dpo.json) | 7/12 | 0 | 0 | 32 vs 31 | 1,180 vs 1,133 |

Both retained every previously solved task. LFM still looped on the join. Gemma cleared the loop comparison but lost an action in the separate translator MCP test. Both consumed more calls and tokens. Later comparison files prefixed with the model name and sft-dpo contain the final checkpoint link, paired counts and deployment gate status once a fully calibrated research checkpoint is available.

## Follow-up behavior

The expanded trial used 556 preference pairs, including 200 follow-up examples after lookups, saves, missing results and other classroom turns. It used partial checkpoints at 56 LFM windows and 52 Gemma windows. The two LFM trials start from different supervised checkpoints, so their differences cannot be attributed to the additional examples alone.

| Trial | Solved | Looped | Unfinished | Calls | Completion tokens |
|---|---:|---:|---:|---:|---:|
| [LFM with follow-ups](lfm-followup-dpo.json) | 5/12 | 2 | 2 | 56 | 2,802 |
| [Gemma with follow-ups](gemma-followup-dpo.json) | 7/12 | 0 | 0 | 31 | 1,122 |

LFM lost the two-hop documentation task after a malformed tool call and remained stuck on the join. Gemma retained the same seven solutions and used eleven fewer completion tokens than stock. That small difference does not establish a speed improvement. No trial has qualified for the website.

## Matched supervised controls

To isolate the effect of the preference update, we quantized the exact pre-DPO weights of the expanded trials. Both sides used the same 128-chunk calibration, turn budget and deterministic sampling. These controls compare partial supervised checkpoints with and without one follow-up DPO epoch.

| Decoder | Multi-step solved | Stuck | Calls | Completion tokens | Translator MCP first action |
|---|---:|---:|---:|---:|---:|
| [LFM SFT at 56 windows](lfm-sft-control.json) | 5/12 | 2 | 55 | 2,768 | 19/24 |
| [LFM plus DPO](lfm-followup-dpo.json) | 5/12 | 2 | 56 | 2,802 | 20/24 |
| [Gemma SFT at 52 windows](gemma-sft-control.json) | 7/12 | 0 | 32 | 1,178 | 22/24 |
| [Gemma plus DPO](gemma-followup-dpo.json) | 7/12 | 0 | 31 | 1,122 | 22/24 |

The extra LFM loop was already present before DPO. Neither preference update changed the number of multi-step solutions. LFM recovered the English sentence-checking case on the [translator's distinct MCP suite](https://github.com/pearsonkyle/free-live-translator/tree/main/eval/mcp-v1). Both trials still scored below stock there. Latency was measured on a shared machine and varied with concurrent jobs.

## Long-document training trials

These experiments use the [Quant-Tuner journal data](https://github.com/pearsonkyle/Quant-Tuner/tree/6dd9862/scripts/mo_sft). Each trial starts with a frozen base decoder and learns a rank-32 projection update on school journals at 4K, 8K and 32K. Native testing used IQ4_XS and the original 128-chunk calibration. The final release run uses a separate calibration. These comparisons use the same single-sample 12-task MCP harness as stock. The training prompts exclude benchmark trajectories.

| Trial | Solved | Looped steps / total steps | Calls | Completion tokens |
|---|---:|---:|---:|---:|
| LFM stock | 6/12 | 10/62 | 51 | 2,236 |
| [LFM supervised journals](lfm-journal.json) | 6/12 | 10/63 | 52 | 2,213 |

Both LFM runs repeated the same failed operation in the database join, beginning at step two and running up to the 12-turn cap. The other eleven tasks terminated. The journal trial preserved the same six solutions and made one additional call. On the separate translator probes, numeric answers in the requested format improved from four to nine out of nine. The long translation still lost its subject at every length. This trial remains unsuitable for promotion.

The comparison includes per-task and total looped steps when the source records contain those counters. A null aggregate means at least one counter was unavailable. Timings include concurrent training and should not be used to claim a speedup.

## Journal and clause comparison

The [clause experiment](https://github.com/pearsonkyle/Quant-Tuner/tree/6fcf77d/scripts/mo_sft) continues each supervised journal adapter on 574 sentence pairs. The separate Gemma preference trial starts from the original decoder. Each comparison file includes hashes, task outcomes, calls, timing and token counts for both sides.

| Trial | Solved | Looped steps / total steps | Calls | Completion tokens | Translator MCP first action |
|---|---:|---:|---:|---:|---:|
| Gemma stock | 7/12 | 0/43 | 31 | 1,133 | 23/24 |
| [Gemma journal preferences](gemma-context.json) | 7/12 | 0/42 | 30 | 1,089 | 23/24 |
| [Gemma supervised journals](gemma-journal.json) | 7/12 | 0/41 | 29 | 1,065 | 22/24 |
| [Gemma plus clauses](gemma-clauses.json) | 7/12 | 0/41 | 29 | 1,051 | 22/24 |
| [LFM plus clauses](lfm-clauses.json) | 6/12 | 10/62 | 51 | 2,171 | 21/24 |

Every trial retained all previously solved tasks. None added a solution. Gemma used fewer calls and tokens, but both supervised variants missed an additional first action in the translator test. All three Gemma trials omitted the deadline from a loan request. LFM still repeated a failed join and lost one exact speech transcription after the clause update. No trial qualified for website promotion.

### Supervised checkpoint at 112 windows

These IQ4_XS snapshots use the deployed calibration matrix to isolate early supervised updates. The LFM and Gemma snapshots saw 1,207,931 and 1,252,581 supervised tokens respectively. Both were taken after 112 of the planned 1,526 packed windows, before preference training. The [checkpoint runner](https://github.com/pearsonkyle/Quant-Tuner/tree/7218ac3/scripts/mo_sft) also measures independent translator tasks. Benchmark trajectories were excluded from training.

| Snapshot | Solved | Looped steps / total steps | Calls | Completion tokens | Median seconds |
|---|---:|---:|---:|---:|---:|
| LFM deployed | 6/12 | 10/62 | 51 | 2,236 | 17.45 |
| [LFM 112](lfm-step-112.json) | 5/12 | 20/72 | 62 | 2,689 | 14.20 |
| Gemma deployed | 7/12 | 0/43 | 31 | 1,133 | 9.95 |
| [Gemma 112](gemma-step-112.json) | 7/12 | 0/44 | 32 | 1,140 | 8.95 |

LFM kept the database join loop and lost a previously solved document lookup to a new repeated action. Gemma retained all seven solutions without looping, using one more call and seven more completion tokens. Training was running concurrently. Single-run medians are sensitive to load.

On the separate translation checks, LFM fell from 11 to 10 of 12 after reviewing meaning and rose from 7 to 8 of 12 on transfer. Gemma improved from 11 to 12 of 12 on meaning and retained 11 of 12 on transfer. It lost all three 8K fact retrievals to dictionary calls even with prompt caching disabled. Neither snapshot qualified for website deployment.

### Preference tuning on the same snapshots

The next comparison uses the same checkpoint weights as the starting point and unchanged calibration. Both trials selected round three of direct preference optimization on 556 training pairs with 147 separate development pairs. No benchmark attempts were included.

| Snapshot | Solved | Looped steps / total steps | Calls | Completion tokens | Median seconds |
|---|---:|---:|---:|---:|---:|
| [LFM 112 + DPO](lfm-step-112-dpo.json) | 5/12 | 20/71 | 61 | 2,647 | 9.75 |
| [Gemma 112 + DPO](gemma-step-112-dpo.json) | 7/12 | 0/42 | 30 | 1,141 | 3.35 |

LFM retained both loops. On the separate tutor checks, its score recovered from 12 to 14 of 14. Gemma recovered the three missing retrievals at 8K but added extra text to each. Gemma's tutor score fell from 13 to 12 of 14, and its first-action MCP score fell from 23 to 22 of 24. Both models kept their post-supervision translation scores. These are small single-run diagnostics under varying load. Neither trial cleared the release requirements.

### Classroom catalog trials at window 112

Each [catalog trial](https://github.com/pearsonkyle/Quant-Tuner/tree/c02302f/scripts/mo_sft) starts from the supervised snapshot. The 360 training pairs cover nine decisions, including how to follow a reference, report an empty search and recognize a circular reference. Development uses 90 pairs with a different catalog. Standard preference training selected round three for Gemma. No LFM round improved the development preference count. The other arm adds chosen-answer supervision, emphasizes the first differing token and raises the learning rate.

| Snapshot | Solved | Looped steps / total steps | Calls | Completion tokens | Median seconds |
|---|---:|---:|---:|---:|---:|
| [Gemma standard](gemma-step-112-classroom.json) | 7/12 | 0/42 | 30 | 1,106 | 6.35 |
| [LFM extra supervision](lfm-step-112-contrastive.json) | 3/12 | 26/69 | 60 | 2,638 | 11.00 |
| [Gemma extra supervision](gemma-step-112-contrastive.json) | 4/12 | 0/34 | 22 | 1,528 | 7.05 |

Standard Gemma retained all seven deployed solutions. Its separate translator checks still missed two workflow confirmations and two of 24 first actions. With extra supervision, both models improved their catalog development scores but lost three previously solved harness tasks each. LFM repeated calls on three tasks. Gemma avoided loops but lost two database tasks and a configuration lookup while producing more tokens. Check solved tasks and completion costs alongside repetition. None of these checkpoints was promoted.

### Three-turn conversations at window 112

The [conversation results](conversation-112.json) cover the same six IQ4_XS decoders as the paired MCP trials, verified by SHA-256. These are separate [website tutor probes](https://github.com/pearsonkyle/free-live-translator/blob/286809b/tests/ai/tutor.live.test.ts) using the app conversation code against a local native server with an 8K context. Each dialogue starts with an empty history. All three replies have to match, avoid apparent instruction echoes and use at most two model rounds per reply. A dictionary lookup is allowed.

| Decoder | Turns matched | Complete dialogues | Median ms per turn | Model rounds | Written pinyin on earlier practice set |
|---|---:|---:|---:|---:|---:|
| Gemma deployed | 11/12 | 3/4 | 2,690.5 | 13 | 7/7 |
| Gemma 112 | 11/12 | 3/4 | 2,606 | 13 | 6/7 |
| Gemma 112 + DPO | 10/12 | 3/4 | 1,853.5 | 13 | 6/7 |
| LFM deployed | 4/12 | 0/4 | 1,582 | 15 | 0/7 |
| LFM 112 | 4/12 | 0/4 | 1,417 | 15 | 0/7 |
| LFM 112 + DPO | 4/12 | 0/4 | 1,075.5 | 15 | 0/7 |

Gemma added an English gloss when asked to return only a character and its reading. Both trained Gemma versions also combined two age expressions in one question on the earlier practice set. LFM echoed instructions and relied on the app dictionary for all seven Mandarin readings. The written check uses a limited vocabulary and does not measure spoken pronunciation. Times are single samples collected during training. Shorter times alone do not establish an improvement. No trial cleared the combined requirements.

### Repetition during conversation practice

The [LFM coaching comparison](lfm-step-112-coaching-rate.json) uses the same window-112 decoder and calibration as the earlier diagnostic experiments. The [training examples](https://github.com/pearsonkyle/Quant-Tuner/blob/786e671/scripts/mo_sft/coaching.py) target quantity corrections, Mandarin readings and short Cantonese conversations. There were 270 training preferences and 90 development preferences. The original learning rates produced no eligible adapter for either model. At a higher rate, LFM improved from 61 to 65 preferred answers in round two. Round three exceeded the general development loss limit. Gemma remained at 88 with both rates.

| LFM decoder | Solved | Tasks with loops | Unfinished | Calls | Completion tokens | Median seconds |
|---|---:|---:|---:|---:|---:|---:|
| Deployed | 6/12 | 1 | 1 | 51 | 2,236 | 17.45 |
| Coaching trial | 6/12 | 1 | 2 | 60 | 2,618 | 9.80 |

The coaching trial lost four first actions on the separate 24-case MCP suite. It matched six of twelve conversation turns, up from four, but three replies repeated the same phrase until the output limit. The slowest turn took 61.1 seconds compared with 5.3 seconds for the deployed model. Three of six 32K native checks passed. The candidate was rejected.

The [website guard](https://github.com/pearsonkyle/free-live-translator/commit/857209c) subsequently detected the three repetitive replies in a replay of 566 stored tutor turns. These scores use raw outputs before that intervention. The MCP harness has no access to the website guard.

### Keeping the learner's original wording

The [verbatim trial](https://github.com/pearsonkyle/Quant-Tuner/blob/c4ccaa0/scripts/mo_sft/verbatim.py) uses 24 training passages and eight separate development passages. Each appears in six tasks on both tool interfaces. It compares copying the source punctuation against dropping it, contrasts grammar checking with explaining a sentence, and distinguishes direct translation from a tool call or a copy of the original. Each run starts from the retained window-112 adapter.

| Candidate | Solved | Tasks with loops | Calls | Completion tokens | Median seconds |
|---|---:|---:|---:|---:|---:|
| [LFM](lfm-step-112-verbatim.json) | 5/12 | 3 | 64 | 3,062 | 14.80 |
| [Gemma](gemma-step-112-verbatim.json) | 7/12 | 0 | 31 | 1,112 | 8.30 |

LFM preferred 76 of 96 development answers, up from 69. It recovered two grammar actions, matching the deployed first-action score of 21/24. It solved one fewer harness task than the deployed model and looped on two more. Gemma preferred 68 answers, up from 64, and kept its deployed harness score and call count. Its first-action score remained 23/24. A request for a word breakdown generated a note call. Both trials were rejected.

On separate translation checks Gemma matched 12/12 core meanings and 11/12 transfer examples. It omitted an age distinction in a sibling comparison and lost conversational context on a character question. LFM matched 9/12 core meanings and 8/12 transfer examples. The [strict native context checks](https://github.com/pearsonkyle/Quant-Tuner/blob/15dcb92/scripts/mo_sft/metrics.py) gave Gemma 4/6 and LFM 3/6 at 32K. Timing measurements include other local training work and do not establish a speedup.

### LFM window 208 and Gemma window 212

The [paired results](comparison-208-212.json) compare each deployed IQ4_XS decoder with a retained supervised snapshot and its third preference round. Each candidate used the existing short calibration for a diagnostic run. The [translation grader](https://github.com/pearsonkyle/Quant-Tuner/blob/4dae43b/scripts/mo_sft/meaning.py) was reapplied to both sides. It accepts the short Mandarin departure verb 开 with the requested morning and time while flagging canceled departures or an incomplete destination. Scores on the two 12-case translation sets are shown separately. The context column requires both correct content and the requested format.

| Decoder | Core | Transfer | First MCP action | Strict 32K | Harness solved | Tasks with loops | Calls | Output tokens | Median seconds |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| LFM deployed | 10 | 7 | 21/24 | 3/6 | 6/12 | 1 | 51 | 2236 | 17.45 |
| [LFM 208](lfm-step-208.json) | 11 | 8 | 19/24 | 3/6 | 5/12 | 1 | 64 | 2627 | 11.60 |
| [LFM 208 + DPO](lfm-step-208-dpo.json) | 10 | 8 | 19/24 | 3/6 | 5/12 | 2 | 64 | 2712 | 9.60 |
| Gemma deployed | 11 | 10 | 23/24 | 4/6 | 7/12 | 0 | 31 | 1133 | 9.95 |
| [Gemma 212](gemma-step-212.json) | 12 | 11 | 23/24 | 4/6 | 6/12 | 0 | 30 | 1155 | 5.05 |
| [Gemma 212 + DPO](gemma-step-212-dpo.json) | 12 | 11 | 22/24 | 4/6 | 6/12 | 0 | 29 | 1157 | 6.15 |

Both Gemma candidates completed the six app workflows and six in-process MCP workflows. Both lost the duplicate issue task in Loop Bench. They changed the resolution but left the status open. They also gave an incorrect tone explanation in one of the longer teaching exchanges. Both LFM candidates lost the two-hop document task. The preference round increased LFM loops and cost despite improved preference loss.

The app's new [dictionary-assisted follow-ups](https://github.com/pearsonkyle/free-live-translator/tree/aa22115/eval/word-choice-v1) are a separate test. The scores here use the original tutor route and raw harness responses. The times are single observations during concurrent training. No checkpoint from this comparison qualified for deployment.

### First differing token experiment

The [training experiment](https://github.com/pearsonkyle/Quant-Tuner/tree/d10a4e8/scripts/mo_sft) compared two actions after the same prefix. Each model trained on 320 library and fieldwork pairs. The [development results](comparison-completion.json) cover 80 museum examples with separate vocabulary and related templates. They measure which of two next tokens the model prefers. They cannot establish whether the model can generate a complete answer.

Gemma 212 stayed at 60/80. No round qualified for export. LFM 208 improved from 55 to 59 by recognizing four more already complete records. It still preferred retrying a locked edit in all ten cases. The selected LFM round used the same short calibration as the earlier diagnostic builds.

| Decoder | Core | Transfer | First MCP action | Strict native 32K | Harness solved | Tasks with loops | Calls | Output tokens | Median seconds |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| LFM deployed | 10/12 | 7/12 | 21/24 | 3/6 | 6/12 | 1 | 51 | 2236 | 17.45 |
| [LFM 208, round 3](lfm-step-208-completion.json) | 11/12 | 8/12 | 19/24 | 3/6 | 5/12 | 1 | 64 | 2636 | 7.85 |

Both decoders passed six app workflows and six in-process MCP workflows. In the separate harness, the candidate lost the two-hop document lookup and got stuck on the database join. It matched the supervised snapshot on both translation scores and tasks solved. Training ran concurrently, so the timing difference needs an isolated repeat. Neither model advanced to release.

### Scheduled comparison at the 256-window threshold

The [paired measurements](comparison-256.json) record the adapter window and decoder digest. The monitor evaluated LFM first. Gemma continued training while it waited. The saved adapters came from windows 252 and 276 respectively. Both use the short diagnostic calibration. LFM's interrupted run was discarded and all checks were repeated against the same decoder digest.

| Decoder | Core | Transfer | First MCP action | Strict native 32K | Harness solved | Tasks with loops | Calls | Output tokens | Median seconds |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| LFM deployed | 10/12 | 7/12 | 21/24 | 3/6 | 6/12 | 1 | 51 | 2236 | 17.45 |
| [LFM 252](lfm-step-256.json) | 11/12 | 8/12 | 18/24 | 3/6 | 5/12 | 2 | 67 | 2986 | 72.85 |
| Gemma deployed | 11/12 | 10/12 | 23/24 | 4/6 | 7/12 | 0 | 31 | 1133 | 9.95 |
| [Gemma 276](gemma-step-256.json) | 12/12 | 11/12 | 23/24 | 4/6 | 6/12 | 0 | 30 | 1162 | 23.95 |

Both models gained one core and one transfer translation but each lost a harness task. LFM got stuck on the schema and join tasks despite passing all 12 fixed recovery checks. Gemma missed the duplicate issue and passed 9/12 recovery checks. Both passed all six in-process MCP workflows. LFM passed all six app workflows. Gemma passed five. It saved the two requested cards but asked an unrelated question instead of confirming the save.

At 32K, LFM matched the requested content on 5/6 and Gemma on 6/6. Gemma added commentary to a translation and restated the instructions around the requested quantity. The strict score counts those formatting errors. Timings reflect single runs under substantial concurrent load and cannot isolate the effect of training. Browser performance remains unverified at this context length. Neither checkpoint qualified for promotion.

### Response to tool errors

Replaying the saved 256-window trajectories with compare.py gives the following counts. Each run has twelve tasks. The retry control is counted separately because a temporary rate limit requires another attempt.

| Decoder | Looped steps | Calls repeated after errors | Consecutive identical errors | Retry control solved |
|---|---:|---:|---:|---:|
| LFM deployed | 10 | 9 | 8 | Yes |
| LFM 252 | 19 | 17 | 15 | Yes |
| Gemma deployed | 0 | 0 | 0 | No |
| Gemma 276 | 0 | 0 | 0 | No |

The middle two columns exclude the retry control. The first counts identical calls immediately following a likely error. The second counts consecutive requests whose last tool response shows the same explicit error from the same tool, even when the model changes arguments. A final call at the turn limit may have no subsequent request showing its result. Missing trajectories yield unavailable counts. These diagnostics supplement the original loop and completion checks. A model can avoid repeats by giving up too early.

LFM 252 repeated failed calls eight times on the schema task and nine times on the join task. The next training experiment uses separate science notebook and language-learning examples. No harness answers are included.

### Targeted retry preferences at the 256-window checkpoint

The [serial comparison](comparison-retry-256.json) uses a fresh deployed control and an intermediate IQ4_XS decoder with the original short calibration. Both ran without training in the background. Timings are single runs. Compare within this pair only.

| Decoder | Solved | Loops | Looped steps | Repeated calls after errors¹ | Calls | Output tokens | Median seconds |
|---|---:|---:|---:|---:|---:|---:|---:|
| LFM deployed | 6/12 | 1 | 10 | 9 | 51 | 2236 | 2.65 |
| LFM 252 + retry DPO | 5/12 | 2 | 20 | 9 | 54 | 2596 | 2.10 |

¹ Excludes the temporary rate-limit control, which both solved. The candidate stopped looping on the schema task but repeated a search after empty results on the two-hop task. The join loop persisted. The candidate gained the missing-document task and lost the two-hop and relabel tasks.

The first epoch improved LFM's preference decisions from 108 to 139 of 156 on a separate development split. Later epochs lost every valid retry in that split. Gemma started at 147, tied it in epoch one, then regressed. No Gemma epoch qualified for a downstream run.

LFM gained two transfer translations (7 to 9 of 12). Core translation stayed at 10/12, strict native 32K stayed at 3/6, and first MCP actions fell from 21 to 18 of 24. App workflows fell from six to five of six. We rejected this adapter. Fewer explicit errors alone would miss the new loop on empty results.

### Empty results

The `empty_search_repeats` counter measures a second failure mode. After a tool returns an empty results array with no next cursor, does the model immediately repeat the same search? The comparison ignores whitespace and changes to the result limit. A different tool, query, page, or filter counts as a different request. The diagnostic is limited to single calls with an explicit query field. It supplements the standard loop detector and does not change the task score.

Replaying the retry DPO comparison above found 11 such repeats on LFM's two-hop task and none on the deployed control. The two runs had identical counts of repeated calls after explicit errors.

### Query reformulation at the 256-window checkpoint

The [search experiment](comparison-search-256.json) used 960 training and 120 development pairs per model. Both started from the retained SFT checkpoint. LFM increased preferred next decisions from 87 to 108. Gemma remained at 108 and missed all ten timeout decisions, so it did not advance to generation. The following numbers come from sequential runs of the deployed and intermediate IQ4_XS decoders using the short calibration.

| Decoder | Solved | Loops | Looped steps | Unchanged empty searches | Calls | Output tokens | Median seconds |
|---|---:|---:|---:|---:|---:|---:|---:|
| LFM deployed | 6/12 | 1 | 10 | 0 | 51 | 2236 | 3.90 |
| LFM 252 + search DPO | 3/12 | 3 | 23 | 1 | 68 | 3035 | 3.25 |

Changing the query reduced identical searches relative to the earlier retry trial. The model still exhausted its turn budget while reformulating searches. The missing-document task triggered a near-repeat loop. The schema and join tasks both looped. The candidate solved the rate-limit control.

Core translation stayed at 10/12 and transfer rose from 7 to 9 of 12. Strict native 32K stayed at 3/6. First MCP actions fell from 21 to 17 of 24. Both app and MCP workflows passed 6/6 on each decoder, but candidate median times increased from 1089 to 1354 ms and 1180 to 1256 ms respectively. We rejected this candidate. These single-run times only describe the paired run.

### Output cost of repeated tool calls

Run `python studies/mo-translator/loop_cost.py PATH` for each completed paired
model folder containing paired.json and the original proxy traces. The offline
audit replays the saved detector thresholds and checks the attempt records
before reporting completion tokens by task and language. No model is loaded.

Loop tokens cover the union of flagged steps. Repeated tool tokens count
whole tool-calling responses after the first step of an exact repeat event.
This excludes the initial attempt, text-only loops and short retries below
the detector threshold. These are observed tokens, not estimated savings.
The report also counts server errors without step usage. Their unreported
token cost is unknown. Keep the original task success and loop scores.

### Gemma intent preference trial

The [paired Gemma results](gemma-intent-1280.json) compare the deployed IQ4_XS model with an export trained on 64 intent preferences from a retained supervised checkpoint. The selected epoch improved from 27 to 28 of 32 development preferences and retained the previously correct decisions. The export used the existing diagnostic calibration.

| Decoder | MCP English | MCP Mandarin | Both languages | Loops | Calls | Output tokens | Total seconds | Translation |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Deployed | 7/12 | 8/12 | 6/12 | 0 | 62 | 2,375 | 22.7 | 34/48 |
| Intent preference | 7/12 | 9/12 | 7/12 | 0 | 62 | 2,638 | 24.9 | 32/48 |

The candidate gained the Mandarin schema task. The saved traces attributed zero completion tokens to detected loops in either run. The 48 translation prompts covered six directions. The candidate scored 2/8 on Mandarin to Cantonese, compared with 5/8 for the deployed model. The MCP runs allocated a 32K context. Separate long-prompt checks are needed to measure recall at that length. This export was held.

### Gemma four-layer LoRA

The [matched IQ4_XS comparison](gemma-four-layer-iq4.json) measures a
440-step adapter folded into the original decoder with the existing
calibration. Both arms ran the same English and Mandarin MCP tasks serially.

| Decoder | MCP English | MCP Mandarin | Loops | Calls | Output tokens | Total seconds | Translation | Strict uncached native 32K |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Deployed | 7/12 | 8/12 | 0 | 62 | 2375 | 21.7 | 34/48 | 3/6 |
| Four-layer LoRA | 7/12 | 8/12 | 2 | 74 | 4178 | 34.7 | 36/48 | 2/6 |

Translation scores are based on semantic review of matched cases.
Both new loops occurred in English. The translation gains coexist with
higher tool use and worse 32K instruction adherence. The candidate did
not qualify for release.

### LFM quiz recovery preferences

The [matched IQ4_XS comparison](lfm-quiz-recovery-iq4.json) follows a
quiz recovery trial on 80 training decisions. It selected epoch 3
after first-token preferences rose from 24/40 to 27/40 on the
separate development split. Full-answer preferences stayed at 7/40.

| Decoder | MCP English | MCP Mandarin | Loops | Calls | Output tokens | Total seconds | Translation | Strict uncached native 32K |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Deployed | 6/12 | 3/12 | 3 | 100 | 4641 | 29.5 | 26/48 | 6/6 |
| Quiz recovery candidate | 6/12 | 3/12 | 6 | 132 | 5725 | 36.6 | 26/48 | 6/6 |

Both decoders passed 11/12 direct recovery checks, including both
quiz decisions. Correct translation contrast pairs fell from 13/24 to
12/24. The six uncached context requests took 74.8 and 87.7 seconds.
The candidate did not qualify for release.

### LFM four-layer LoRA

The [matched IQ4_XS results](lfm-four-layer-iq4.json) compare the deployed
decoder with a stock-based adapter trained for 264 supervised updates.
Quiz recovery preferences improved from 6/40 to 28/40 on the separate
development split. All ten affected tensors changed after requantization,
with the same calibration matrix and no changes to other tensor payloads.

| Decoder | MCP English | MCP Mandarin | Loops | Calls | Output tokens | Total seconds | Translation | Strict uncached native 32K |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Deployed | 6/12 | 3/12 | 3 | 100 | 4641 | 29.5 | 26/48 | 6/6 |
| Four-layer LoRA | 5/12 | 2/12 | 6 | 106 | 5069 | 32.1 | 26/48 | 3/6 |

The native 32K translation, negation and tool cases failed after training.
The six cold requests took 72.1 seconds deployed and 80.2 seconds adapted.
Direct recovery fell from 11/12 to 9/12. Both quiz responses remained
correct under generated recovery checks. The candidate did not qualify
for release.

### Gemma mixed-context training

The [matched IQ4_XS results](gemma-mixed-context-iq4.json) compare the
deployed decoder with a stock-based adapter trained for 22 supervised
updates on short and long documents. Five training inputs reached
approximately 32,550 tokens. The same calibration matrix changed the
twelve intended tensors during requantization.

| Decoder | MCP English | MCP Mandarin | Loops | Tool calls | Output tokens | Loop Bench seconds | Translation | Strict uncached native 32K |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Deployed | 7/12 | 8/12 | 0 | 62 | 2375 | 21.4 | 34/48 | 3/6 |
| Mixed context | 7/12 | 8/12 | 0 | 57 | 2246 | 20.1 | 34/48 | 4/6 |

The candidate recovered the end-of-document fact. The two long
translation requests still returned extra text. Exact semantic review
scores stayed at 34/48, with 16/24 contrasts fully correct. The 32K
results are native Metal measurements with zero cached prompt tokens.

The pinned website harness improved from 22/24 to 23/24 on single
workflows, with median app time rising from 493 to 523 ms and median
MCP time from 524 to 564 ms. Generated conversation threads fell from
12/12 to 11/12 after the assistant omitted the in-app guide action.
The candidate did not qualify for release.

### LFM protected preferences

The [matched IQ4_XS results](lfm-protected-preference-iq4.json) compare
the deployed decoder with a four-layer adapter selected after 54
updates. On 56 separate development examples, full-answer preferences
rose from 28 to 29 and first-token preferences from 41 to 48 without
losing a correct preference. The 108-step checkpoint lost one correct
first-token preference, so it was excluded.

| Decoder | MCP English | MCP Mandarin | Loops | Tool calls | Output tokens | Loop Bench seconds | Translation | Strict uncached native 32K |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Deployed | 6/12 | 3/12 | 3 | 100 | 4641 | 29.2 | 26/48 | 6/6 |
| Protected preferences | 4/12 | 4/12 | 4 | 100 | 4796 | 30.0 | 26/48 | 6/6 |

Both decoders preserved 13/24 translation contrasts. The six uncached
context requests took 80.6 and 90.7 seconds. Direct recovery fell from
11/12 to 9/12, and the candidate missed the next-quiz decision. The
development preference gains did not transfer to held-out tool workflows.
The candidate did not qualify for release.

### Gemma translation scope and app actions

The [matched IQ4_XS follow-up](gemma-scoped-sft-iq4.json) adds 25
supervised updates to the mixed-context adapter. Five inputs reach
approximately 32,550 tokens. Training covers single-field translations
from longer documents and contrasts explaining a feature with opening it.

| Decoder | MCP English | MCP Mandarin | Loops | Calls | Output tokens | Loop Bench seconds | Translation | Strict uncached native 32K |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Deployed | 7/12 | 8/12 | 0 | 62 | 2375 | 21.8 | 34/48 | 3/6 |
| Scoped supervised follow-up | 7/12 | 9/12 | 0 | 62 | 2417 | 22.5 | 34/48 | 4/6 |

The candidate kept the end-of-document recall gain. Both long
translation answers still included unrelated text. The 48 short
translation replies matched existing reviewed replies and retained
16/24 correct contrasts. Website and MCP workflows stayed at 22/24
combined. Generated threads fell from 12/12 to 11/12 after the
assistant again omitted the in-app guide action.

An offline 32K replay on the same Chrome build used Apple WebGPU
with all 36 layers offloaded for both decoders. The browser reproduced
the native 3/6 to 4/6 gain. The first request took 101.7 seconds
deployed and 101.3 seconds adapted. All six took 106.8 and 106.3
seconds respectively. Each decoder used a fresh browser profile.
The two translation cases still failed, so the candidate did not
qualify for release.

### LFM outcome preferences

[Development results](lfm-outcome-development.json) cover 160 training
and 80 development decisions about retries, confirmed and uncertain
writes, and quiz fallback. At 160 updates, preferred full answers rose
from 30/80 to 48/80. Preferred first tokens rose from 41/80 to 62/80,
with seven previously correct decisions lost. Authorized fallback
saves fell from 8/8 to 2/8 on first-token preference, and permitted
retries fell from 3/4 to 2/4. Both checkpoints failed the preservation
criterion. The trial did not select a decoder for native, Loop Bench
or browser evaluation.

### Gemma translation scope preferences

The [matched IQ4_XS results](gemma-scoped-preference-iq4.json) pair the
deployed decoder with a ten-update length-normalized preference
follow-up to the earlier mixed-context adapter. Two prompts exceeded
32,500 tokens. The intended reply stayed preferred in five of six
development comparisons, with no change in the preferred choices.

| Decoder | MCP English | MCP Mandarin | Loops | Calls | Output tokens | Loop Bench seconds | Translation | Strict uncached native 32K |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Deployed | 7/12 | 8/12 | 0 | 62 | 2375 | 21.9 | 34/48 | 3/6 |
| Scoped preference follow-up | 7/12 | 8/12 | 0 | 57 | 2273 | 21.1 | 34/48 | 4/6 |

Both long-context translation replies still included extra text.
Website and MCP workflows rose from 22/24 to 23/24 combined, while
generated threads fell from 12/12 to 11/12 due to the missing guide
action. The candidate did not qualify for release.

### Independent translation transfer and offline replay

The [matched transfer results](translation-transfer-iq4.json) use 72
unseen prompts and 36 meaning contrasts, with twelve prompts in each
direction between English, Simplified Mandarin and colloquial Cantonese.
The cases cover aspect, conditions, lending direction, time, quantity
scope and translating an instruction as text. One review applied the
same rubric to both arms, accepting faithful paraphrases and checking
the requested script and register.

| Family | Decoder | Answers | Both sides of contrast | Median native time |
|---|---|---:|---:|---:|
| LFM | Deployed | 17/72 | 8/36 | 85.2 ms |
| LFM | Protected preferences | 16/72 | 7/36 | 91.6 ms |
| Gemma | Deployed | 33/72 | 12/36 | 101.8 ms |
| Gemma | Scoped preference follow-up | 32/72 | 11/36 | 94.2 ms |

All 24 prompts requiring Cantonese output failed for both LFM decoders.
The Gemma preference candidate passed four of six offline 32K checks,
up from three for the deployed decoder. Both used Apple WebGPU with 36
layers offloaded. The first request took 101.5 and 101.6 seconds, and
the full suite took 106.5 and 106.6 seconds, deployed and adapted
respectively. Translation and negation still failed.

The separate LFM retry with extra weight on previously correct first
decisions lost six such decisions at each checkpoint and produced no
release candidate. The first-fork Gemma trial kept the same two
preferred choices on six development examples. Its separate native
IQ4_XS replay passed 4/6 at 32K versus 3/6 for the deployed model,
taking 50.0 versus 49.0 seconds across six uncached requests.
Translation and negation remained incorrect. Both arms passed 34/48
core translation prompts and 16/24 contrasts. On Loop Bench the
candidate passed 7/12 English and 9/12 Mandarin tasks, compared with
7/12 and 8/12 deployed. Both arms had zero detected loops. Recorded
attempts took 20.2 seconds for the candidate and 19.6 seconds deployed.
Website and MCP workflows stayed at 22/24 combined. In the separate
conversation test, the candidate missed the guide action and scored
11/12 versus 12/12 deployed.
None of these diagnostics changes the Agent Loop Index.

### LFM reviewed dialect and tool preferences

A stock-based trial mixed 108 reviewed translation decisions with 160
tool-recovery and translation controls. On 116 development comparisons,
full-answer preferences rose from 58 to 70 at the midpoint and to 75
at the end. First-token preferences rose from 66 to 86 and 91,
while five and nine previously correct first-token choices regressed.
At the final checkpoint, all eight authorized fallback decisions and
one permitted retry regressed. The Cantonese target full-answer score
held at 7/16. The trial selected no adapter for release evaluation.
These are teacher-forced comparisons. The [recorded development
results](translation-transfer-iq4.json) include the category counts.

### Translation scope and recovery follow-up

The [matched results](scope-and-recovery-iq4.json) record model, server
and protocol hashes for the serial runs. Each Loop Bench arm used one
greedy attempt per task. The English controls for the Mandarin and
Cantonese pairs ran separately.

| Decoder | English paired with Cantonese | Cantonese | Cantonese loops | Cantonese tool calls | Cantonese output tokens | Cantonese elapsed seconds |
|---|---:|---:|---:|---:|---:|---:|
| LFM deployed | 6/12 | 2/12 | 2 | 56 | 2453 | 15.3 |
| Gemma deployed | 7/12 | 6/12 | 0 | 30 | 1398 | 12.4 |
| Gemma scope follow-up | 7/12 | 6/12 | 0 | 31 | 1463 | 12.9 |

On the separate English and Mandarin pair, Gemma stayed at 7/12 in
English and improved from 8/12 to 9/12 in Mandarin. Both decoders had
zero loops. The candidate made 65 calls against 62 for the deployed
decoder, using 2,513 and 2,375 output tokens respectively. These paired
runs leave the English Agent Loop Index unchanged.

Gemma trained for 92 updates. On 154 held-out preference cases, preferred
first decisions rose from 135 to 138, with all three gains on translation
prefixes. The matched IQ4_XS candidate passed 35/48 core translation
prompts and 36/72 transfer prompts, against 34/48 and 33/72 deployed.
Six uncached native 32K requests took 50.208 seconds for the candidate
and 49.044 seconds deployed. Strict passes improved from 3/6 to 4/6.
Single-turn app and MCP workflows held at 22/24. Multi-turn workflows
fell from 12/12 to 11/12 after the assistant skipped the guide lookup
when the learner asked for directions. The candidate fell short of the
release criteria.

The LFM trial replaced 32 training examples while holding category
counts fixed. On 170 held-out preferences, the final checkpoint improved
preferred full answers from 76 to 88 and preferred first decisions from
92 to 122. It chose the stop response in all eight confirmed-action
cases. Four authorized fallbacks and one permitted retry regressed at
both checkpoints. The trial ended at the preference stage without
selecting a decoder for native evaluation.

### Reduced-strength LFM recovery

The [matched run](lfm-recovery-strength-iq4.json) records both tested
adapter strengths, the selected IQ4_XS decoder and the outcome of each
paired task. The selected adapter used update 134 at 0.315 strength. On
170 held-out choices, four additional first-token decisions favored
stopping. All previously correct choices were preserved. Full-answer
preferences stayed at 76/170.

| Benchmark language | Deployed successes | Candidate successes | Deployed loops | Candidate loops |
|---|---:|---:|---:|---:|
| English paired with Mandarin | 6/12 | 6/12 | 1 | 1 |
| Mandarin | 3/12 | 4/12 | 2 | 2 |
| English paired with Cantonese | 6/12 | 6/12 | 1 | 1 |
| Cantonese | 2/12 | 2/12 | 2 | 2 |

The two loops in both Chinese language runs remained in the database
schema and join tasks.

Both decoders passed 6/6 uncached native 32K checks. Median response time
increased from 13.252 to 14.706 seconds. Both passed 11 recovery cases
with zero repeats in that suite, and both completed all 24 single-turn
and 12 multi-turn app and MCP steps. Single-turn median latency increased
from 428 to 464 ms in the app and 394 to 476 ms over MCP. The multi-turn
median decreased from 427 to 374 ms in this run.

Reviewed translation held at 26/48 on core prompts and improved from
17/72 to 18/72 on transfer prompts. The candidate fell short of the
translation and efficiency gates, so it did not advance to browser testing.

In a separate guide replay, the earlier Gemma scope decoder and the deployed
decoder both requested the guide on both frozen histories. This reproduced
the successful guide choice and left the intermittent failure from the
full workflow suite unresolved.

### LFM translation and schema follow-up

The [paired diagnostic](lfm-translation-schema-iq4.json) compares the
deployed decoder with a four-layer adapter at update 309 and 0.18
strength. The training pack used 619 preferences. The selected adapter
preserved the stock decisions on 352 development choices. It gained two
full-answer preferences and five first-token preferences.

| Benchmark language | Deployed successes | Candidate successes | Deployed loops | Candidate loops |
|---|---:|---:|---:|---:|
| English | 6/12 | 6/12 | 1 | 1 |
| Mandarin | 3/12 | 4/12 | 2 | 3 |

The candidate solved two new Mandarin tracker tasks and lost a previously
solved documentation configuration task. Its Mandarin rate-limit attempt
made 10 retries and hit the turn cap. The deployed decoder used two
retries on that task. English completion stayed at six, with one more
tool call and 18 more output tokens in the candidate run. These are
single-sample results on matched prompts and seeds.

The separate translation review stayed at 26/48 on core prompts and
rose from 17/72 to 18/72 on transfer prompts. Both arms scored zero for
English-to-Cantonese and Mandarin-to-Cantonese on both suites. The
candidate missed the translation and loop gates and was held from release.

### Gemma translation and schema follow-up

The [paired diagnostic](gemma-translation-schema-iq4.json) compares the
deployed decoder with the retained strength-0.32 checkpoint. It gained
two guide decisions on the 340-case development set and preserved every
previously correct decision. This export used the 128-chunk diagnostic
importance matrix. It was withheld from release.

| Benchmark language | Deployed successes | Candidate successes | Deployed loops | Candidate loops |
|---|---:|---:|---:|---:|
| English | 7/12 | 7/12 | 0 | 0 |
| Mandarin | 8/12 | 9/12 | 0 | 0 |

The candidate preserved every previously solved task. It used 33
versus 31 calls in English and 32 versus 31 in Mandarin. Completion
tokens rose from 1,133 to 1,166 in English and from 1,242 to 1,321 in
Mandarin. These are matched single-sample tool benchmarks.

Reviewed translation improved from 34/48 to 38/48 on core prompts and
from 33/72 to 36/72 on transfer. English-to-Cantonese transfer answers
fell from five to four. On the uncached native 32K replay, the candidate
improved from three to four passes out of six by recovering the
end-of-context retrieval case. Both 32K translations repeated source
or neighboring text. Median native 32K latency was 8.14 seconds for
stock and 8.33 seconds for the candidate in this replay.

### LFM website workflows and translation follow-ups

The [workflow and translation-switch results](lfm-translation-switch-iq4.json)
use the same LFM decoders as the schema follow-up. In the general workflow
suite, both arms passed all 24 app and MCP cases and all 12 multi-turn steps.
Request and tool-call counts held steady. Median latency fell from 493 to
483 ms for single-turn app cases, from 453 to 442 ms for single-turn MCP
cases, and from 371 to 342 ms for multi-turn cases. The localized guide
replay remained at two passes in six per arm.

Translation switches were tested in twelve separate 8K conversations, six
in the app and six in MCP. Each conversation requested a translation and
then a different target language for the same original sentence. Semantic
review accepted equivalent wording and checked that the requested language
and original facts survived the switch. Both arms produced a correct first
translation in two of twelve conversations and a correct second translation
in one of twelve. Neither completed both translations correctly in any
conversation. Both made 27 unrequested tool calls across the 24 turns, all
in app mode, and fell back to tool receipts three times. Median switch
latency was 303 ms for the deployed decoder and 340 ms for the candidate.

### Cantonese MCP with the schema follow-up decoders

The [paired Cantonese benchmark](cantonese-schema-iq4.json) reuses the
same decoder weights tested in the schema follow-ups. Both arms used
the same twelve tasks, prompts, seeds and 32K native runtime.

| Model | Cantonese successes, deployed → candidate | Loops, deployed → candidate | Calls, deployed → candidate |
|---|---:|---:|---:|
| Gemma | 6/12 → 6/12 | 0 → 0 | 30 → 31 |
| LFM | 2/12 → 2/12 | 2 → 2 | 56 → 59 |

Both candidates solved the same individual English and Cantonese tasks
as their deployed counterparts. On Cantonese prompts, Gemma used 1,446
output tokens versus 1,398 and LFM used 2,513 versus 2,453. Cantonese
median latency was 0.9 seconds in all four arms. Both LFM decoders hit
the turn limit on the Cantonese database join and schema tasks.

### Gemma translation target switches

The [reviewed switch results](gemma-translation-switch-iq4.json) compare
the deployed decoder with the retained strength-0.32 schema follow-up
using the same 12 two-turn conversations as the LFM switch evaluation.

| Surface | Correct first translations, deployed → candidate | Correct switches, deployed → candidate | Clean threads, deployed → candidate |
|---|---:|---:|---:|
| App | 3/6 → 3/6 | 2/6 → 1/6 | 2/6 → 1/6 |
| MCP | 1/6 → 1/6 | 1/6 → 2/6 | 0/6 → 0/6 |

The candidate gained one English-to-Simplified-Mandarin switch in MCP
and lost an English-to-Cantonese switch in the app. Median switch
latency rose from 268 to 277 ms. Unrequested tool calls fell from one
to zero. The total of three correct switches in twelve conversations
left the candidate short of the release requirement.

### LFM retry and Cantonese follow-up

The [paired retention results](lfm-retry-retention-iq4.json) compare the
deployed decoder with update 309 at 0.18 adapter strength. The reduced
adapter gained two full-answer and seven first-token preferences across
352 development cases, with no loss of a previously correct decision.

| Benchmark | Deployed | Candidate |
|---|---:|---:|
| English Loop Bench successes | 6/12 | 6/12 |
| Mandarin Loop Bench successes | 3/12 | 4/12 |
| Core translation | 26/48 | 26/48 |
| Transfer translation | 17/72 | 19/72 |
| Simulated dictionary retry decisions | 15/30 | 16/30 |
| Tool calls after a required stop | 7 | 6 |

Mandarin tool calls fell from 49 to 43 and its loops stayed at two.
The candidate lost the previously correct Mandarin configuration lookup.
English loops stayed at one, and calls increased from 51 to 52.
The dictionary gain was a Mandarin MCP reply that stopped after exhausting
the requested retry budget. This test simulates provider failures using
the app's lookup schema. It measures a model decision given a tool history.

Both arms scored zero for English-to-Cantonese and Mandarin-to-Cantonese
in the core and transfer suites. The candidate did not clear the
translation or Loop Bench gates.

The same decoder passed all six uncached 32K cases, matching the deployed
decoder on retrieval, translation, negation and tool selection. Median
elapsed time rose from 12.13 to 12.92 seconds across the six cases. Both
arms passed 11 of 12 recovery cases with zero repeated calls. App and MCP
workflows each stayed at 12/12, and both arms passed every step of the
multi-turn workflow. The candidate lost two Mandarin MCP checks on a
separate held-out save and recall sequence.

### Target-language routing

A [matched app and MCP replay](translation-switch-routing.json) kept the
deployed decoders fixed and changed how explicit translation and language
switch requests reach the model. Gemma improved from 3 to 8 correct
switches out of 12 and LFM moved from 1 to 2. Median switch latency went
from 268 to 91 ms for Gemma and from 303 to 85 ms for LFM. Gemma went
from one unrequested tool call to zero, and LFM went from 27 to zero.

The English-language commands and fixture passages were identical between
arms. The routing change isolates the original passage and the requested
target. Both models still lost details or used the wrong register in
some translations.

### Gemma excerpt training at 32K

[Six excerpt-only updates](gemma-isolated-excerpts-iq4.json) improved the
Gemma preference score from 289 to 290 out of 340 over the retained adapter.
The private IQ4_XS export passed four of six uncached 32K cases, up from
three for the deployed decoder. It retrieved the final fact and kept the
correct tool call. Both long translation cases still failed the strict
output check. The candidate included unrelated context or echoed the
source alongside the translation. Median native elapsed time was
8.09 seconds for the candidate and 8.14 seconds for the deployed decoder.

| Held-out translation | Deployed | Candidate |
|---|---:|---:|
| Core answers | 34/48 | 39/48 |
| Core pairs | 16/24 | 18/24 |
| Transfer answers | 33/72 | 36/72 |
| Transfer pairs | 12/36 | 15/36 |
| English to Cantonese transfer answers | 5/12 | 4/12 |

The candidate fell short of the translation gate and was withheld.

The [localized replay](localized-translation-switch.json) uses the same
source passages and changes the commands to Mandarin or Cantonese.
With the translation route, Gemma improved from 0 to 8 correct switches
out of 12, and LFM moved from 1 to 2. Gemma's median switch time fell
from 723 to 96 ms and LFM's from 907 to 84 ms. Unrequested tool calls
dropped from 3 to zero for Gemma and from 39 to zero for LFM. The same
deployed weights ran in both arms. Errors in terminology, time and
language variety remain.

The [deployment receipt](published-baseline-hosts.json) records the live
GitHub Pages and Hugging Face Space revisions and the browser chunks that
pin both model packages. The decoder and projector hashes in each site
match Hugging Face's file metadata at the pinned revisions. The combined
downloads are about 2.98 GB for Gemma and 1.26 GB for LFM. This verifies
the published artifacts used as baselines for the comparisons above.

The [output-boundary follow-up](gemma-32k-output-boundary.json) rejected
answers that surrounded the correct translation with copied source text
or adjacent details. It retained 4/6 uncached 32K passes, equal to the
excerpt-only candidate and above the deployed model's 3/6. Both long
translation responses still included extra text. The median native time
was approximately 8.10 seconds, in line with the excerpt-only candidate.

A second follow-up penalized opening with a source heading or repeating
the original passage. It held at 289/340 development preferences. One
translation preference improved and one protected localized guide
preference regressed. The adapter failed qualification before native
export.

A full-answer trial interleaved six translation and six guide examples.
Under full-answer preference scoring, it gained three cases and lost
none, improving from 261/340 to 264/340. The native checkpoint still
passed 4/6 uncached 32K requests at a median of 8.03 seconds. It
answered the departure note with an unrelated sentence and surrounded
the otherwise correct pencil-order translation with delimiter text.
The checkpoint missed the gate for further release checks.

The LFM [caption comparison](lfm-retry-retention-iq4.json) added 24 reviewed
Cantonese clip examples and preserved the order of the original 619
examples. Both runs used the same 352 development cases. The two final
checkpoints each preferred 24 of 52 correct Cantonese-target answers.
With the new captions, the final checkpoint lost six previously correct
first-token decisions across development. The earlier run lost seven.
Neither full checkpoint qualified for export.

The update-321 caption checkpoint at 18% strength advanced to diagnostics.
Its core translation score was 26/48, equal to deployed LFM, and transfer
rose from 17/72 to 18/72. Both scored zero on English-to-Cantonese and
Mandarin-to-Cantonese. Loop Bench was unchanged at 6/12 in English and
improved from 3/12 to 4/12 in Mandarin. Mandarin tool calls fell from
49 to 43 and loops stayed at two. The Mandarin configuration task
regressed. The checkpoint failed the translation and Loop Bench gates.

The excerpt-only Gemma checkpoint scored 7/12 in English Loop Bench,
matching deployed Gemma, and improved from 8/12 to 9/12 in Mandarin.
Neither arm looped. Tool calls increased from 31 to 33 in English and
from 31 to 32 in Mandarin. Median English task time rose from 0.7 to
0.8 seconds, and the Mandarin median stayed at 0.85 seconds. This
checkpoint also fell short of the Loop Bench gate.

The update-321 LFM caption checkpoint also matched the deployed decoder
on all six uncached native 32K cases. Median elapsed time went from 13.13
to 14.24 seconds. Both arms passed 11 of 12 recovery cases with zero
repeats. These measurements use the same request hashes and runtime.

Replacing the prompts for 12 of the caption examples with BaoBao’s
standalone translation prompt kept the answer targets and all 352
development cases fixed. At the final update, the checkpoint still
preferred 24 of 52 Cantonese-target answers and lost six previously
correct first-token decisions across development. It cleared the
full-strength export gate at neither checkpoint.

The earlier caption checkpoint at 18% strength passed all 24 basic app
and MCP workflows and all 12 threaded steps, matching the deployed
decoder. Median time on the threaded steps rose from 361 to 435 ms.
In the separate review-receipt probe, it lost both Simplified Chinese MCP
save and recall turns, falling from 3/8 to 1/8 overall.

On the matched Cantonese MCP benchmark, the 18% caption checkpoint kept
2/12 successful Cantonese tasks and reduced loops from two to one.
Cantonese tool calls fell from 56 to 51. English held at 6/12 with one
loop, and English tool calls went from 51 to 52.

The standalone-prompt trial's 18% adapter qualified for private native
testing with no protected development losses. It matched the earlier
caption adapter on core translation (26/48), transfer (18/72), and
English and Mandarin Loop Bench success (6/12 and 4/12). Both adapters
scored zero on English-to-Cantonese and Mandarin-to-Cantonese translation.
The standalone-prompt adapter matched stock on all 24 main app and MCP
workflows and all 12 threaded steps. The separate review-receipt test
fell from 3/8 to 1/8 after both Simplified Chinese MCP turns regressed.

The focused LFM continuation started from the retained retry adapter.
Across the same 352 development cases, preferred answers rose from 187
to 190 and Cantonese-target answers rose from 23/52 to 25/52. The final
checkpoint lost 12 previously correct first-token decisions against its
starting adapter and 11 against stock. Neither checkpoint qualified for
native export.

An 18% movement from the retained adapter toward the final update kept
188/352 preferred answers and 24/52 Cantonese-target answers. It still
lost two first-token decisions against its starting adapter, on
stopping after a rejected action and returning a Cantonese-to-English
translation, and failed qualification.

Adding retained-adapter rehearsal for stop decisions and
Cantonese-to-English translation raised the final first-token score
from 216/352 to 242/352. Correct stop decisions after a rejected action
rose from 8/22 to 10/22, and Cantonese-to-English first-token decisions
in the role-and-time cases stayed at 5/8. The checkpoint still lost five
first-token decisions against its starting adapter and failed export
qualification.

### Explicit stopping and external recovery trial

An eight-layer preference adapter trained on 150 reviewed pairs, including 50 explicit terminal-stop contrasts, failed protected development on two translation decisions. The earlier 75-update checkpoint was quantized privately and evaluated for diagnostic evidence. It is excluded from the deployed catalog.

| Language | Stock solved | Candidate solved | Detected candidate loops | Calls, stock → candidate |
|---|---:|---:|---:|---:|
| English | 6/12 | 6/12 | 1 | 51 → 51 |
| Simplified Mandarin | 3/12 | 3/12 | 3 | 49 → 57 |
| Cantonese | 2/12 | 2/12 | 1 | 56 → 45 |

The Mandarin rate-limit retry count rose from 2 to 10 and the schema retry count from 0 to 8. The Cantonese schema retry count rose from 8 to 9. Tool-effect completion in the actual website improved from 5/8 to 7/8, but short translation acceptance fell from 43/120 to 42/120, language switching from 8/24 to 6/24, and unscoped long receipt recall regressed. All six cold 32K probes passed for both. Offline browser text, image and audio smoke checks passed, while the translation fixture failed for both. [Exact paired diagnostic record](lfm-balanced-recovery-trial.json).
