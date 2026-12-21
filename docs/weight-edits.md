# Do small weight edits stop loops? What we measured

Weight-space programming means changing a few weights by hand (scaling what single MLP neurons
write, or removing one direction) instead of training, and keeping the edit if a measurement
improves. Published work reports that edits this small remove repetition loops in small models.
This note records what happened when we tried to reproduce one such result and to extend the
method to the small models we benchmark.

**Short answer.** In our tests no edit reduced looping beyond what an edit of the same size at
random positions does, on any of the four models, for either kind of loop. We did not
reproduce the published Gemma 4 E2B result. We tested nothing larger than Gemma 4 E4B, so this
says nothing about models above about 5B parameters.

Models: Ternary Bonsai 2 2B (Q2_0), Gemma 4 E2B and E4B (QAT Q4_0 GGUF), and, in section 7,
LFM3-1.7B (QAD Q4_0 GGUF). Everything ran on 4 CPU
cores through llama.cpp. Intervals are 95%, from resampling whole prompts or tasks.

## Two kinds of loop

- **Inside one generation.** The model is asked for a long factual list and starts repeating
  entries until the token limit. This is what the published edits target.
- **Across agent turns.** The model reissues a tool call it already made, with the same result.
  This is what the agent loop benchmark measures and what matters for agent use.

## 1. The published E2B edit, on list prompts

The claim (arXiv 2606.13705): scaling two MLP neurons of Gemma 4 E2B, layer 10 neuron 3513 by
-0.8 and layer 12 neuron 3838 by 3.0, takes looping generations on long list prompts from 6 or
7 of 64 to 0 of 64.

Our test: 8 list prompts of the same kind (constellations, episode lists, Pokémon, elements,
plays, counties) x 8 seeds, reasoning off, 2,048 new tokens, temperature 0.7, top-p 0.95,
top-k 64, no repetition penalty. Two controls apply the same two factors to random neurons of
the same layers. A generation counts as looping if it hits the token limit while repeating, ends
in a short periodic tail, or has 20 consecutive list entries with at most 5 distinct ones.

| E2B, 64 generations | loops (any definition) | difference from unedited |
|---|---|---|
| unedited | 12 | |
| published edit | 11 | -2 points (-9 to +6) |
| random edit 1 | 17 | +8 points (0 to +17) |
| random edit 2 | 10 | -3 points (-12 to +8) |

The published edit is indistinguishable from the unedited model and from one of the two random
edits. Under the strictest single definition (periodic tail) it goes from 4 to 1, and so does
random edit 2.

## 2. The same question on the other models

Unedited looping on the same 64 generations:

| model | loops (any) | hit the token limit looping |
|---|---|---|
| Bonsai 2 2B | 40 | 27 |
| Gemma 4 E2B | 12 | 7 |
| Gemma 4 E4B | 12 | 2 |

Bonsai loops on every prompt, so it is where an edit has the most room to help. E4B's loops are
almost all on one prompt (8 of 12).

**Bonsai edit search.** For each layer we took the residual shift between the looping part of
a generation and the text before it, picked the three MLP neurons per layer whose output most
aligns with that shift, and zeroed them in three bands of six layers (18 neurons per band). Each
band has a control that zeroes 18 random neurons of the same layers. Four prompts were used to
pick and compare (dev); the other four were held out.

| Bonsai, dev prompts, 32 generations | loops (any) | guided minus random |
|---|---|---|
| unedited | 26 | |
| layers 4-9: guided / random | 27 / 27 | 0 points (-19 to +19) |
| layers 10-15: guided / random | 22 / 26 | -12 points (-22 to -3) |
| layers 16-21: guided / random | 24 / 26 | -6 points (-38 to +19) |

The middle band was the only candidate, so it went to the held-out prompts:

| Bonsai, layers 10-15 | unedited | guided | random | guided minus random |
|---|---|---|---|---|
| held-out prompts (32) | 14 | 16 | 19 | -9 points (-22 to +6) |
| all 8 prompts (64) | 40 | 38 | 45 | -11 points (-19 to -3) |

The guided edit does not lower looping against the unedited model (38 against 40 of 64, -3
points, -19 to +9). It only does less damage than removing random neurons. That is not a fix.

## 3. Loops across agent turns

Measured by replaying recorded agent sessions from this benchmark up to a step and sampling the
next reply several times; a "futile" step is one where every available call has already been
made with the same result. Unedited, E2B repeats an old call in 70% of replies on futile steps
and 13% on the others.

| test | result |
|---|---|
| Published two-neuron edit, E2B | repeats on futile steps 70% to 72% (-2 to +6 points) |
| Zero 88 guided neurons, E2B | 67% against 71% for 88 random neurons, 70% unedited |
| Zero 57 guided neurons, E4B | 58% against 59% random, 60% unedited |
| Steer along the futile-step direction at run time, E4B | repeats fall as much as along a random direction (0 points, -19 to +32); the model stops calling tools instead of choosing a new action |
| Read candidate neurons from the weights alone | no standout neurons in Bonsai, E2B or E4B |

On the agent loop benchmark's MCP suite none of the three models looped at all (0 of 12 tasks
each, one sample), so there was nothing for an edit to fix there; their failures are wrong
answers.

## 4. Where in the network is the decision? (activation patching)

If a small edit could fix agent loops there should be a layer where the model's state on a
futile step differs from its state on a productive step in a way that drives the reply. We
tested that directly: on a futile step, replace the residual state at the last prompt position,
one layer at a time, with the state from a productive step (the same task, or another task),
and sample the reply. The control replaces it with the state from a different futile step.

Bonsai, 24 futile steps from 17 tasks. Unpatched: 14 repeat, 8 new action, 2 no call.

| layer | donor: same task | donor: other task | control: other futile step | other task minus control, repeats |
|---|---|---|---|---|
| 4 | 14 | 13 | 15 | -8 points (-24 to +8) |
| 7 | 14 | 14 | 14 | 0 points (-13 to +12) |
| 11 | 13 | 13 | 14 | -4 points (-17 to +10) |
| 14 | 13 | 13 | 17 | -17 points (-33 to -4) |
| 18 | 13 | 12 | 11 | +4 points (-16 to +29) |
| 22 | 8 | 10 | 12 | -8 points (-24 to +8) |

Cells are repeats out of 24. Swapping in a productive state leaves repeats at 12 to 14 of 24 at
every layer but the last, against 14 unpatched. The one interval that excludes zero (layer 14)
comes from the control rising to 17, not from the donor lowering repeats. Only at the last
layer with a same-task donor do repeats fall (8 of 24), which is expected: that state is nearly
the output itself. So in Bonsai no single layer's state at the decision position carries the
choice to repeat. It is consistent with the edits above not working: the behaviour is not
held in one place a few neurons could change. Only one position was patched; a decision spread
over earlier positions would not show here.

Gemma 4 E2B, 20 futile steps from 13 tasks. Unpatched: 14 repeat, 2 new action, 4 no call.
Cells are repeat / new action / no call, out of 20.

| layer (of 35) | donor: same task | donor: other task | control: other futile step | same task minus control, repeats |
|---|---|---|---|---|
| 7 | 15 / 2 / 3 | 13 / 3 / 4 | 14 / 5 / 1 | +5 points (-12 to +21) |
| 16 | 7 / 1 / 12 | 10 / 1 / 9 | 15 / 3 / 2 | -40 points (-67 to -12) |
| 24 | 6 / 3 / 11 | 9 / 1 / 10 | 14 / 4 / 2 | -40 points (-63 to -18) |
| 32 | 8 / 4 / 8 | 10 / 0 / 10 | 13 / 3 / 4 | -25 points (-53 to +6) |

E2B differs from Bonsai: from layer 16 up, a productive state does lower repeats, and the
control does not. But the repeats turn into replies with no tool call (8 to 12 of 20), not into
new actions (0 to 4 of 20, against 2 unpatched). This matches the run-time steering result in
section 3: the state that can be moved is "call a tool or stop", not "which call to make".
Stopping on a futile step is arguably better than repeating, but it is not what the published
edits claim, and the two-neuron edit did not produce even that.

Gemma 4 E4B, 20 futile steps from 13 tasks. Unpatched: 11 repeat, 3 new action, 6 no call.

| layer (of 42) | donor: same task | donor: other task | control: other futile step | same task minus control, repeats |
|---|---|---|---|---|
| 8 | 13 / 2 / 5 | 11 / 3 / 6 | 10 / 4 / 6 | +15 points (0 to +29) |
| 19 | 10 / 4 / 6 | 11 / 3 / 6 | 11 / 5 / 4 | -5 points (-15 to 0) |
| 29 | 9 / 3 / 8 | 9 / 4 / 7 | 10 / 5 / 5 | -5 points (-24 to +17) |
| 38 | 8 / 3 / 9 | 7 / 4 / 9 | 10 / 5 / 5 | -10 points (-30 to +14) |

E4B looks like Bonsai: no layer where a productive state changes the reply more than the
control does. Repeats drift down toward the top of the network (8 of 20 at layer 38 against 11
unpatched) but the control drifts with them, and what replaces a repeat is again a reply with
no call, not a new action (2 to 4 of 20 everywhere).

Across the three models: in none of them does a single layer's state at the decision position
move the model from repeating to a new action. In E2B it can move the model from repeating to
stopping. Twenty to twenty-four steps per model is a small sample; a difference under about 25
points would not be visible.

## 5. More than one layer, more than one position

Section 4 patched one layer at one position. This follow-up asks whether patching more at once
does better. On the same futile steps, with the same productive-step donor ("same task") and
the same futile-step control, it overwrites:

- two adjacent layers, or every captured layer, at the last prompt token;
- one layer, two layers, or every captured layer, at each of the trailing tokens the two
  prompts share (up to 8).

Cells are repeat / new action / no call.

### Gemma 4 E2B (20 steps; unpatched 14 / 2 / 4)

| Patched | Productive state | Control | Change in repeats vs control |
|---|---|---|---|
| layers 16 + 24, last token | 6 / 3 / 11 | 14 / 4 / 2 | -40 points (-65 to -18) |
| layers 24 + 32, last token | 8 / 4 / 8 | 13 / 3 / 4 | -25 points (-52 to +5) |
| layers 7, 16, 24, 32, last token | 10 / 4 / 6 | 13 / 5 / 2 | -15 points (-43 to +14) |
| layer 16, trailing tokens | 7 / 1 / 12 | 15 / 3 / 2 | -40 points (-67 to -14) |
| layers 16 + 24, trailing tokens | 6 / 3 / 11 | 14 / 4 / 2 | -40 points (-63 to -18) |
| layers 7, 16, 24, 32, trailing tokens | 9 / 6 / 5 | 12 / 5 / 3 | -15 points (-45 to +14) |

Two layers do nothing one layer did not. Patching layers 16 and 24 gives the same verdict on
all 20 steps as patching layer 24 alone, and layers 24 and 32 the same as layer 32 alone. That
is expected: overwriting the state at a later layer replaces what the earlier layer wrote at
that position. Adding layer 7 weakens the effect, in line with layer 7 alone doing nothing in
section 4. New actions stay at 1 to 6 of 20 in every row and never differ from the control by
more than the interval; the repeats that go away still become replies with no call.

The trailing-token rows are a weak test. The two prompts usually differ right up to the last
token, so the shared window is a single token on 13 of the 20 steps and those rows mostly
repeat the last-token ones.

### Bonsai 2 2B (24 steps; unpatched 14 / 8 / 2)

| Patched | Productive state | Control | Change in repeats vs control | Change in new actions vs control |
|---|---|---|---|---|
| layers 11 + 14, last token | 12 / 11 / 1 | 13 / 9 / 2 | -4 points (-25 to +18) | +8 points (-15 to +31) |
| layers 14 + 18, last token | 13 / 11 / 0 | 13 / 10 / 1 | 0 points (-19 to +20) | +4 points (-15 to +22) |
| layers 4, 7, 11, 14, 18, 22, last token | 8 / 15 / 1 | 12 / 10 / 2 | -17 points (-44 to +14) | +21 points (-4 to +43) |
| layer 14, trailing 8 tokens | 10 / 14 / 0 | 10 / 11 / 3 | 0 points (-29 to +29) | +12 points (-14 to +36) |
| layers 11 + 14, trailing 8 tokens | 11 / 12 / 1 | 10 / 13 / 1 | +4 points (-14 to +23) | -4 points (-19 to +9) |
| layers 4 to 22, trailing 8 tokens | 11 / 12 / 1 | 10 / 14 / 0 | +4 points (-14 to +22) | -8 points (-25 to +7) |

No row separates from the control. The largest gap is all six layers at the last token: 15 new
actions of 24 against 10 for the control. Its interval includes zero, and the stronger version
of the same patch, all six layers across eight tokens, shows nothing (12 against 14), so we
read it as noise. In Bonsai the two prompts always share the full eight trailing tokens, so
the trailing-token rows are a real test here, and they are flat. Patching with another futile
step's state moves replies about as much as patching with a productive one.

### Gemma 4 E4B (20 steps; unpatched 11 / 3 / 6)

| Patched | Productive state | Control | Change in repeats vs control | Change in new actions vs control |
|---|---|---|---|---|
| layers 19 + 29, last token | 10 / 4 / 6 | 11 / 5 / 4 | -5 points (-26 to +17) | -5 points (-28 to +16) |
| layers 29 + 38, last token | 8 / 3 / 9 | 10 / 5 / 5 | -10 points (-30 to +15) | -10 points (-30 to +10) |
| layers 8, 19, 29, 38, last token | 8 / 4 / 8 | 8 / 5 / 7 | 0 points (-19 to +19) | -5 points (-27 to +17) |
| layer 29, trailing tokens | 9 / 3 / 8 | 10 / 5 / 5 | -5 points (-25 to +17) | -10 points (-29 to +9) |
| layers 19 + 29, trailing tokens | 10 / 4 / 6 | 12 / 5 / 3 | -10 points (-26 to +10) | -5 points (-26 to +16) |
| layers 8, 19, 29, 38, trailing tokens | 11 / 3 / 6 | 8 / 5 / 7 | +15 points (-9 to +40) | -10 points (-29 to +9) |

Flat in every row. New actions with a productive state are 3 or 4 of 20 throughout, at or
below the control's 5. As in E2B the shared window is short (one token on 7 of the 20 steps,
eight on one), so the trailing-token rows are a weak test here too.

Across the three models, patching more layers or more positions did not do what one layer
could not. In none of them does it move the model from repeating to a new action. E2B keeps
its one effect, from repeating to stopping, and two layers there reproduce the later layer
alone. The limits of section 4 still apply: 20 to 24 steps per model, so a difference under
about 25 points would not be visible, and in the two Gemma models the trailing-token test
covers little more than the last token.

## 6. The published edit on the full benchmark

The edited Gemma 4 E2B was run through the ranked setting of edition 0.1 (28 tasks, 3 samples, the
same sampling as the unedited entry: temperature 1.0, top_p 0.95, top_k 64, no penalty, reasoning
off). Intervals are 95% bootstrap intervals over tasks, paired by task.

| | Solved | Any loop | Stuck in a loop |
|---|---|---|---|
| Unedited E2B | 50% (42/84) | 7% (6/84) | 1% (1/84) |
| Published two-neuron edit | 46% (39/84) | 15% (13/84) | 1% (1/84) |
| Difference | -4 points (-12 to +4) | +8 points (+1 to +15) | 0 |

The edit does not help in agent tasks. It solves about as many tasks, and it loops more often,
though it recovers from those loops as often as the unedited model. The entry is on the board as
`gemma-4-e2b-qat-q4_0-published-edit` and on the Space's Edits page.

## 7. LFM3-1.7B: guided neuron edits and patching against repeated tool calls

LFM3-1.7B (Liquid's QAD Q4_0) loops more than any other text model on the board: in the ranked
setting it repeats itself in 36% of attempts and stays stuck in 26%. Its 24 layers mix 13
short-convolution blocks with 11 attention blocks, so it is also a different architecture from
the three models above. Both tests below use its recommended sampling (temperature 0.1,
top_k 50), where it loops most.

**Steps.** From its recorded ranked runs we rendered 40 pairs of agent steps from 10 tasks: a
futile step (every available tool call had already been made, and the model repeated one)
and a productive step from the same session.

### Guided edits with random controls

The tasks were split in half. On the dev half we took, per layer, the direction from the mean
productive state to the mean futile state (residual at the last prompt token). For each MLP
neuron we scored how much its output column in `ffn_down` writes along that direction, and
zeroed the top 3 or top 10 per layer in one band of six layers. Each guided edit has a control
that zeroes the same number of random neurons in the same layers. All edits were scored on the
held-out half: 18 futile steps × 3 seeds = 54 replies per condition. Intervals are 95%
bootstrap intervals over tasks.

| Layers | Neurons per layer | Guided: repeat / new call | Random: repeat / new call | New calls, guided − random |
|---|---|---|---|---|
| unedited | | 93% / 7% | | |
| 0–5 | 3 | 100% / 0% | 98% / 2% | −2 (−6 to 0) |
| 0–5 | 10 | 96% / 4% | 98% / 2% | +2 (0 to +6) |
| 6–11 | 3 | 100% / 0% | 93% / 7% | −7 (−18 to 0) |
| 6–11 | 10 | 93% / 7% | 98% / 2% | +6 (0 to +18) |
| 12–17 | 3 | 91% / 9% | 94% / 6% | +4 (0 to +9) |
| 12–17 | 10 | 89% / 11% | 93% / 7% | +4 (0 to +9) |
| 18–23 | 3 | 93% / 7% | 98% / 2% | +6 (0 to +18) |
| 18–23 | 10 | 96% / 4% | 91% / 9% | −6 (−12 to 0) |

No edit stopped LFM3 repeating: every condition repeats on 89–100% of replies, and no reply in
any condition ended without a tool call. The largest guided gain over its control is 4 to 6
points, within the spread of the random controls themselves (−6 to +2 against the unedited
model), and two of the eight guided edits did worse than their control.

### Activation patching

As in section 4, we overwrote the residual at the last prompt token of a futile step, one layer
at a time (layers 4, 7, 11, 14, 18 and 22 of 24), with the residual from the productive step of
the same session ("same"), from another session's productive step ("other"), or from another
futile step (the control). 20 pairs from 7 tasks.

Unpatched, the model repeats on 19 of 20 steps. Under every patch at every layer it repeats on
19 or 20 of 20, and no patch differs from the control by more than one step (5 points, interval
0 to +18). Unlike Gemma 4 E2B, no layer even turns repeats into replies without a tool call.

**Conclusion.** In LFM3-1.7B we found no layer whose state, and no set of MLP neurons whose
weights, move the model away from repeating a call at a futile step. For this model the change
that does cut looping is in sampling: temperature 0.7 to 1.0 halved its loop rate without
losing solved tasks ([lfm3-sampling.md](lfm3-sampling.md)).

## What this does and does not show

- In our setup the method did not work on any of the four models, including the one case
  where a specific published edit could be tested directly.
- A direction or a set of neurons that separates looping from non-looping states was readable
  in every model. Editing along it did not change behaviour more than a random edit. Readable
  is not the same as controllable.
- Random controls matter. Without them, the Bonsai middle band (22 against 26) and the E2B
  strict-definition result (4 to 1) would each have looked like a win.

Limits, each of which could explain a failed reproduction:

- The paper could not be fetched from this environment, so the list prompts are our own
  paraphrases of the kinds it names, not its prompts.
- Weights are the QAT Q4_0 GGUF, not necessarily the checkpoint the paper edited; neuron
  indices may not carry over between them. We did not test the authors' released edited model.
- The E4B edit from the same paper (three layer-18 neurons) was not tested: we did not have
  the indices.
- Base rates are low on E2B (12 of 64), so only a large effect would be visible. The paper's
  claim (to zero) is large enough that we would expect to see it.
- One seed set, 64 generations per condition, reasoning off only.
- LFM3-1.7B was tested only at temperature 0.1 and only on futile steps, with one direction
  per layer from 14 dev pairs.
- Nothing above E4B was run, so whether the method works on larger models is open.
- Other published weight-space results (for example removing a direction from two layers of a
  0.8B model to stop reasoning loops) were not tested.

## Reproduce

The edit scales columns of `blk.N.ffn_down.weight` in the GGUF (one column is one MLP neuron of
layer N; factor 0 removes what it writes) and requantizes only the touched blocks. Generate
with the settings in section 1 from the edited and the unedited file, with the same seeds, and
compare against at least two random edits of the same shape. The scripts used here are not
part of this package.
