# Types and boundaries

**Discipline:** shape the data so invalid states can't be built, and check input once, where it enters.

In coursework the input is usually well formed, and a data structure holds what the assignment says it
holds. In production, data arrives from users, files and other services, and a value checked in one
function is passed to ten others that can't tell whether it was checked. These ideas move the check into
the type, so the compiler carries the proof. Whole classes of bugs, such as a missing case in a switch or
an unchecked email address reaching the database, then fail to compile instead of reaching users.

The entry format is the one `verification.md` describes. Entries marked (proposed) were added after the
review and await a verdict.

## Making wrong states impossible

### Algebraic data types (sum types, tagged unions)
Hope (Burstall, MacQueen and Sannella, 1980) and ML; now in Rust, Swift, Kotlin, Scala and TypeScript.
**Asks:** model "one of these" as a closed sum type with one variant per case, each variant carrying only
the data that case has.
**Check:** no record with a kind field plus fields that mean something only for some kinds.
**Explainer:** A product type (a struct) holds this and that; a sum type holds this or that. Without sum
types, people write a struct with a status field and several nullable fields, and every reader has to
know which fields go with which status. With them, the shape of the data says so and the compiler enforces
it.
**You know it as:** disjoint unions and Cartesian products. The "algebra" is that the number of possible
values adds for a sum and multiplies for a product.

### Make illegal states unrepresentable
Yaron Minsky, Effective ML (2010).
**Asks:** choose types so that every value the program can build is a valid state, instead of checking
validity at run time.
**Check:** for each type, try to write down an invalid value. If it compiles, the type is too loose.
**Explainer:** Minsky's example is a network connection. A record with a state field, a last-ping time
and a session id lets you build a disconnected connection that still has a session id. Making each state
a variant with only its own fields removes that possibility. Fewer representable states also means fewer
states to test.

### Exhaustiveness checking
ML-family compilers; TypeScript's `never`; typescript-eslint's switch-exhaustiveness-check.
**Asks:** the compiler must prove every variant is handled, and a default or wildcard arm over a closed
type doesn't count as handling.
**Check:** a missing case is an error, not a warning, and the linter rejects wildcard arms on closed
unions.
**Explainer:** A sum type pays off when you add a variant, because the compiler lists every place that
must now handle it. A default arm removes that place from the list, so the new case falls silently into
code written for something else. That is why the rule bans defaults over closed unions in particular.
**With agents:** when an agent adds a variant, the compiler's list is a complete to-do list it can't skip.

### Statecharts and explicit state machines
David Harel, Statecharts (1987); XState.
**Asks:** model behaviour as states and allowed transitions, and make a transition that isn't in the
table impossible to take.
**Check:** the machine is defined in one place, and every transition is either in it or rejected.
**Explainer:** Behaviour spread across booleans such as isLoading, hasError and isSubmitted allows
combinations nobody designed, such as loading and failed at once. An explicit machine lists the states
and transitions, so those combinations can't occur. Harel's statecharts add nesting and parallel regions,
which keep the machines small.

### Phantom types and typestate
Strom and Yemini, typestate (1986); Leijen and Meijer, phantom types (1999).
**Asks:** put an object's state in its type, so calling an operation in the wrong state is a compile
error.
**Check:** an operation valid in only one state (reading an open file, submitting a validated form) takes
the type of that state.
**Explainer:** A handle of type `File<Open>` has a read method and `File<Closed>` doesn't, so reading a
closed file doesn't compile. The type parameter exists only for the compiler, which is why it is called a
phantom.

### Boolean blindness
Robert Harper (2011), crediting Dan Licata.
**Asks:** when the caller needs to know why, return the evidence or a named variant, not a bare boolean.
**Check:** no function returns a boolean that its caller then has to interpret again.
**Explainer:** `isValid(x)` returns true and forgets what it learned, so the caller still holds an
unchecked x. A function that returns the validated value or an error carries the result forward. Boolean
arguments have the same problem: in `copy(a, b, true, false)`, nobody can tell what the two flags mean.

### Null as the billion-dollar mistake (option types)
Tony Hoare: null in ALGOL W (1965), and his "billion-dollar mistake" talk (2009).
**Asks:** make absence a case in the type (Option, Maybe, or `T | undefined` under strict checks), so the
compiler makes every caller handle it.
**Check:** strict null checking is on, and no type hides a null that means "not found".
**Explainer:** When any reference can be null, any dereference can crash, and nothing tells you which
ones. An option type puts the possibility in the signature. Hoare added null to ALGOL W because it was
easy to implement, and later called it his billion-dollar mistake.

### Semipredicate problem (in-band signalling)
A classic name in programming folklore; C's `getchar` returning EOF is the textbook case.
**Asks:** don't let an ordinary value double as an error signal; return a separate case.
**Check:** no -1, empty string or null meaning "not found" in an API where those are also real values.
**Explainer:** `indexOf` returning -1 works until someone uses the result as an index without checking.
`getchar` returns an int rather than a char so that EOF can sit outside every possible character. A sum
type separates the two cases cleanly.

### Half-open intervals
Edsger Dijkstra, Why Numbering Should Start at Zero (EWD831, 1982).
**Asks:** represent ranges as [start, end), with the start included and the end excluded.
**Check:** every range type and API states its convention, and the convention is half-open unless there
is a reason otherwise.
**Explainer:** With [start, end), the length is end minus start, adjacent ranges meet without
overlapping, and the empty range is start equal to end. A closed range gets each of these wrong by one,
which is where many off-by-one errors in dates, pagination and slicing come from.

## Proving it once, at the boundary

### Parse, don't validate
Alexis King (2019). The failure it prevents is shotgun parsing (Momot, Bratus, Hallberg and Patterson,
2016).
**Asks:** turn input into a type that proves it is valid, once, where it enters, and pass only that type
further in.
**Check:** past the boundary, no function takes a raw string or dictionary for a value that has a parsed
type.
**Explainer:** A validator checks input and hands it back unchanged, so the rest of the program holds a
plain string and has to trust that someone checked it. A parser returns a new type, such as Email, that
only the check can build, so the compiler proves every later use is valid. Shotgun parsing is the
failure it prevents: checks scattered through the code, so some path always acts on input before it has
been checked.
**You know it as:** the difference between a predicate on strings and a constructor of a subset type.
**With agents:** agents add defensive re-validation everywhere. A parsed type makes it unnecessary and
makes the boundary visible.

### Opaque types and smart constructors (newtypes)
ML's abstract types; Haskell's `newtype`; branded types in TypeScript.
**Asks:** make the constructor private to one module, so the only way to get a value is through the
function that checks it.
**Check:** only the defining module can build the type without the check, and no cast elsewhere forges
one.
**Explainer:** An Email type is only as good as the guarantee that every Email went through the
validator. Hiding the constructor makes that guarantee a property of one module instead of the whole
codebase. The `Html` class in the lint notes is an example: its constructor is private, so building one
from a plain string doesn't compile.

### Primitive obsession and stringly typed code
Fowler and Beck, Refactoring (1999); Jenkins on `string -> string`.
**Asks:** give domain values their own types (UserId, Cents, a path) instead of raw strings and integers.
**Check:** core signatures rarely take a bare string or int for a value with domain meaning, and
`string -> string` functions live only in genuine string libraries.
**Explainer:** `send(to: string, from: string)` compiles with its arguments swapped. With
`send(to: Recipient, from: Sender)` it doesn't. A string can hold anything, so a function from string to
string documents nothing about what it accepts. Small wrapper types cost little and carry meaning the
compiler can check.

### Nominal vs structural typing (proposed)
Java, Rust and Haskell are nominal; TypeScript and Go's interfaces are structural.
**Asks:** know whether your language treats two types with the same shape as the same type, and brand
the ones that must not mix.
**Check:** in a structural language, identifiers and units that share a representation are branded.
**Explainer:** In a nominal language, a type is identified by its name, so UserId and OrderId differ even
if both wrap a string. In a structural one, a type is identified by its shape, so two object types with
the same fields are interchangeable. Structural typing is convenient, but it lets an OrderId pass where a
UserId belongs unless you add a brand.

### Units of measure (proposed)
Andrew Kennedy's work, built into F#; NASA's Mars Climate Orbiter (1999).
**Asks:** carry units in the type, or at least in the name, so incompatible quantities can't combine.
**Check:** no bare float for a physical or monetary quantity crosses a module boundary.
**Explainer:** The Mars Climate Orbiter was lost because one team's software produced pound-force seconds
where another's expected newton-seconds. F# checks units at compile time at no run-time cost. Without
language support, a wrapper type per unit, or the unit in every name, gets much of the benefit.

### Total vs partial functions
David Turner, Total Functional Programming (2004).
**Asks:** a function returns a result for every input its type admits. If some inputs have no answer,
narrow the input type or widen the output type.
**Check:** nothing takes the head of a possibly empty list without a non-empty type or an optional
result.
**Explainer:** The head of an empty list has no answer, so a partial `head` crashes. A total version
either takes a NonEmptyList or returns an option. Either way the type now says what the function does,
and the caller can't forget the empty case.

## Contracts and substitution

### Design by contract
Bertrand Meyer, Eiffel and Object-Oriented Software Construction (1988).
**Asks:** state each function's preconditions and postconditions, and each class's invariant, as part of
its interface, and check them.
**Check:** important functions say what they require and what they guarantee, and types or assertions
enforce it.
**Explainer:** A contract assigns blame. If a precondition fails, the caller is wrong; if a postcondition
fails, the function is. Types carry part of a contract and assertions carry the rest.

### Abstraction function and representation invariant
Tony Hoare (1972); Liskov and Guttag, Abstraction and Specification in Program Development (1986).
**Asks:** for each data structure, say what a concrete value means (the abstraction function) and which
concrete values are legal (the representation invariant).
**Check:** a `checkRep` function asserts the invariant, and tests call it after every operation.
**Explainer:** A sorted array used as a set has a representation invariant (sorted, no duplicates) and an
abstraction function (the set of its elements). Writing both down tells you what each operation must
preserve. It is the run-time version of making illegal states unrepresentable, for the cases the type
system can't express.

### Liskov substitution principle
Barbara Liskov (1987); Liskov and Wing (1994).
**Asks:** a subtype accepts everything its supertype accepts and promises everything its supertype
promises.
**Check:** tests written against the supertype pass for every subtype.
**Explainer:** A Square that inherits from Rectangle breaks code that sets width and height separately,
even though a square is a rectangle in mathematics. The principle concerns behaviour, not
classification: a subtype may not strengthen preconditions or weaken postconditions.

### Variance (covariance and contravariance) (proposed)
Type theory; Java's covariant arrays and their ArrayStoreException.
**Asks:** know which way subtyping flows through containers and functions, and keep mutable containers
invariant.
**Check:** no covariant mutable containers, and function parameters are checked contravariantly
(TypeScript's strictFunctionTypes).
**Explainer:** If Cat is a subtype of Animal, a read-only list of cats can stand in for a read-only list
of animals. A mutable list can't, because someone could add a dog to it. Java's arrays allow it and throw
an exception at run time. Functions go the other way: a function that accepts any animal can stand in for
one that accepts cats.
**You know it as:** the Liskov substitution principle, applied to type constructors.

## Stronger type systems

### Correct by construction
Edsger Dijkstra and the formal methods tradition.
**Asks:** build the program so that a property holds because of how it is put together, rather than
testing for it afterwards.
**Check:** for each important property, say whether types, structure or tests carry it, and prefer the
first two.
**Explainer:** Testing samples; construction rules out. A query builder that only produces parameterised
SQL can't produce an injection, however it is called. Most of this file is techniques for moving a
property from tests into construction.

### Curry–Howard correspondence (propositions as types) (proposed)
Haskell Curry (1934); William Howard (1969, published 1980); Philip Wadler, Propositions as Types (2015).
**Asks:** read a type as a claim and a program of that type as its proof, so a richer type can carry a
richer guarantee.
**Check:** a way of thinking rather than a rule: when a guarantee matters, ask whether a type could state
it.
**Explainer:** A function of type A to B is a proof that A implies B, a pair is "and", and a sum type is
"or". With dependent types the claims can be as precise as "this list is sorted", which is how proof
assistants such as Lean and Coq work. In ordinary languages it explains why types rule out whole classes
of bugs.

### Type-driven development (proposed)
Edwin Brady, Type-Driven Development with Idris (2017).
**Asks:** write the types first, then fill in the implementation, guided by what the compiler says each
gap needs.
**Check:** new modules start from type signatures that are reviewed before the bodies are written.
**Explainer:** A precise signature constrains the implementation so much that sometimes only one sensible
program fits. Typed holes let you ask the compiler what type a missing piece must have. Even in ordinary
languages, the types are the cheapest place to find a design mistake.
**With agents:** you write the types and an agent writes the bodies. The compiler then checks the agent
against your design.

### Dependent and refinement types
Martin-Löf type theory; Idris, Agda and Lean; Freeman and Pfenning, refinement types (1991); Liquid
Haskell.
**Asks:** where a property matters enough, state it in the type: a vector of length n, an integer above
zero, an index within bounds.
**Check:** used where an invariant is critical and expressible, and not where a test would be cheaper.
**Explainer:** A refinement type attaches a predicate to an existing type, such as integers greater than
zero, and an automatic solver checks it. Dependent types let types mention values, so a function can
promise to return a list exactly one longer than its input. Both make more properties correct by
construction, at the cost of more effort to satisfy the checker.

### Linear and affine types (ownership) (proposed)
Jean-Yves Girard, linear logic (1987); Philip Wadler, Linear Types Can Change the World! (1990); Rust's
ownership.
**Asks:** track how many times a value is used, so the compiler guarantees that a resource is released
once, a buffer isn't shared while it is mutated, or a token is spent once.
**Check:** in Rust, `unsafe` and `clone` aren't used to get around ownership errors without a stated
reason.
**Explainer:** A linear value must be used exactly once and an affine value at most once. Rust's ownership
is affine, which is how it prevents use-after-free and data races without a garbage collector. The same
idea fits file handles, transactions and one-time tokens in any language that supports it.

### Effect systems
Lucassen and Gifford (1988); Koka; algebraic effects in OCaml 5; ZIO in Scala and Effect in TypeScript.
**Asks:** put a function's side effects (I/O, failure, state, randomness) in its type, so callers and
tests can see and control them.
**Check:** core logic has no effects in its type, and effects enter only through declared requirements.
**Explainer:** A type usually says what a function returns but not whether it reads the clock or writes
to the network. An effect system records that too, which turns the rule of no hidden inputs into
something the compiler checks. ZIO and Effect approximate it by making effects values that run at the
edge of the program.

### Soundness and escape hatches (proposed)
Type theory; the lint notes' ban on casts and suppressions.
**Asks:** treat every cast, `any`, non-null assertion and suppression comment as a hole in every
guarantee above, and ban or confine them.
**Check:** the linter rejects `as`, `any`, `!`, `@ts-expect-error`, `unsafe` and `unwrap` outside a few
reviewed modules.
**Explainer:** A type system is sound if a well-typed program can't go wrong in the ways the types rule
out. TypeScript is deliberately unsound in places, and a single cast turns checking off locally. One cast
can forge an Email or an Html value and undo the design, so the escape hatches decide what the types are
worth.
**With agents:** agents reach for casts to make errors go away. The ban turns each one into a design
question.

## Failures this file prevents

- A new case falls into code written for another, because of a default arm.
- Unchecked input acting deep inside the program.
- A null dereference, a swapped argument, mixed units, an off-by-one range.
- Combinations of flags or fields that nobody designed.
- A forged value that skipped its check through a cast.
