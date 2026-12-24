# Where the rules come from

These studies inform the design. None evaluates this skill. The sections after the first group
retain the notes behind versions 0.1–0.4. See [the design](../DESIGN.md) for what to test.

## Choosing and checking a method

- Loewenstein, Thompson and Gentner, [Analogical Learning in Negotiation Teams](https://groups.psych.northwestern.edu/gentner/papers/LoewensteinThompsonGentner03.pdf)
  (2003). Teams that compared two cases applied a strategy to a new negotiation more often
  than teams that studied the cases separately. This suggests asking what a learner needs to
  compare. Whether a particular layout or timing helps is a separate question.
- Militello and Hutton, [Applied cognitive task analysis](https://web.mit.edu/16.459/www/Militello98.pdf)
  (1998). Their interviews locate difficult decisions and elicit the cues, strategies and common
  mistakes involved. We borrow the questions. A model's answer is a hypothesis about the task,
  with none of the evidentiary weight of interviewing an experienced practitioner.
- Zhou et al., [Self-Discover](https://arxiv.org/abs/2402.03620) (2024). They select and adapt
  reasoning procedures to the task before solving instances. Elicit supplies a few conditional
  probes and leaves the resulting procedure specific to the request.
- Cheng et al., [Specular, sections 7.2–7.3](https://arxiv.org/pdf/2607.25333v3#page=9)
  (2026). Agents with the official TLA+ skills could still omit important behaviour. The full
  system supplies modelling guidance, tools, checks against real executions and revision loops.
  The comparison motivates including intermediate evidence and conditions for changing course.
  It cannot isolate the effect of instructional text.
- Li et al., [SkillsBench, appendix D.6](https://arxiv.org/pdf/2602.12670v4#page=21)
  (2026). In their diagnostic comparison, self-generated skills trailed the direct baseline
  on three configurations. The authors describe confounds including discovery, budgets and
  shared state. One failure mode matters especially here. A worker can inherit an unjustified
  assumption from a polished procedure. Carry uncertainty into the handoff, check the original
  request independently and keep a direct control.

## Answering only the question asked

- Wu and Fard, HumanEvalComm (2024, arXiv:2406.00215). Given ambiguous, inconsistent or incomplete
  coding problems, more than 60% of responses still wrote code instead of asking a question.
- Laban, Hayashi, Zhou and Neville, LLMs Get Lost in Multi-Turn Conversation (2025,
  arXiv:2505.06120). On underspecified multi-turn tasks performance fell 39% on average; models
  commit to early assumptions. Giving all the information in one turn largely restores it.
- Zhang, Knox and Choi, Modeling Future Conversation Turns to Teach LLMs to Ask Clarifying
  Questions (ICLR 2025, arXiv:2410.13788). Preference labelling judges a reply on its prior
  context, which rewards answering over asking.
- Vero et al., BaxBench (ICML 2025, arXiv:2502.11844). Exploit-tested backends: about half of
  the correct programs were exploitable. Models are "capable but not attending" to security; a
  reminder naming the scenario's CWEs gave the best security but cost functional correctness.

Used for: settling the questions an expert would ask first, reaching the fields the request does not
name, and keeping functional checks beside hardening ones.

## Self-critique works only against something

- Huang et al., Large Language Models Cannot Self-Correct Reasoning Yet (ICLR 2024,
  arXiv:2310.01798). Intrinsic self-correction did not help and sometimes hurt (GPT-4 on GSM8K,
  95.5 to 89.0). Stating the requirements in the first prompt scored 81.8 in one call against
  67.0 after seven rounds of self-correction.
- Gou et al., CRITIC (ICLR 2024, arXiv:2305.11738). Critique with tools gained 7.7 F1 on QA; the
  same loop without tools changed F1 by -0.03 and +2.33.
- Tyen et al., LLMs cannot find reasoning errors, but can correct them given the error location
  (2023, arXiv:2311.08516). The bottleneck is finding the error.
- Cook et al., TICKing All the Boxes (2024, arXiv:2410.03608). Self-refinement against generated
  yes/no checklists gained 7.8 points on LiveBench reasoning where plain Self-Refine degraded.
- Tony et al., Prompting Techniques for Secure Code Generation (ACM TOSEM, arXiv:2407.07064).
  Naming specific CWEs cut weaknesses about 60%; a security-focused critique-and-revise pass cut
  them 78% for GPT-4. Recognizing a known weakness class is easier than finding a reasoning error.

Used for: criteria written into the brief before the work, and checks that name specific weakness
classes rather than asking generally for care.

## Personas and the prompter's apparent level

- Zheng et al., When "A Helpful Assistant" Is Not Really Helpful (Findings of EMNLP 2024,
  arXiv:2311.10054). 162 personas on multiple-choice MMLU gave no accuracy gain over no persona.
- Kim, Yang and Jung, Persona is a Double-edged Sword (2024, arXiv:2408.08631). Role-play prompts
  degraded reasoning on 7 of 12 datasets.
- Tony et al. (above). The "act as a security expert" style prompt produced the most weaknesses of
  every technique tested.
- Xu et al., ExpertPrompting (2023, arXiv:2305.14688). An instruction-specific description of what
  an expert would attend to was preferred by a GPT-4 judge, on answers about 27% longer.
- Poole-Dayan, Roy and Kabbara (2024, arXiv:2406.17737) and Perez et al. (2022, arXiv:2212.09251).
  Answer quality drops for users who appear less educated or less fluent.

Used for: the panel's principles written into the brief instead of a role given to the doer, and
naming the purpose and audience first. None of these studies tests open-ended thoroughness, which is
the case this skill targets.

## Naming the idea brings it to bear

- Tony et al. (above). Naming the specific CWEs in the prompt cut weaknesses about 60%, where the
  "act as a security expert" prompt produced the most. A named weakness class is a term of art.
- Vero et al., BaxBench (above). Naming the scenario's CWEs gave the best security but cost
  functional correctness: a term pressed on the work has a price where it does not fit.
- Alexander, Ishikawa and Silverstein, A Pattern Language (1977), and Gamma, Helm, Johnson and
  Vlissides, Design Patterns (1994). A named pattern lets practitioners refer to a whole solution,
  with its context and the problem it solves, in a word or two.
- Practitioner reports, December 2026, which are observations rather than tests. lauren (@poteto) on
  X, 2 December, listed terms such as coyote time, optimistic UI and linearizability under "learn new
  words. you can only ask for what you can imagine"; swyx on X, 3 December, answered with a backend
  list (idempotency was named as missing in the replies). Kit Langton, interviewed on Joel Hooks's
  channel in "Why AI Makes New Programming Languages Possible Again" (2026, at 44:14), called it
  "buzzword engineering": knowing the words gives "okay results" because "the agents can sort of fill
  out the details".

Used for: gathering terms of art as a step of their own, keeping only load-bearing ones with their
reasons, and the line from each term to a check.
