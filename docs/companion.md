# The quilt companion

A spatial, read-only view of one conductor: the plan, the gates between scenes, the departments they depend on, and the rules that have fired.

> **Not running PCHI?** For a map like this in a page of your own, use [quilt-canvas](https://github.com/SuperInstance/quilt-canvas)
> [directly](original-tools.md#quilt-canvas).

![The companion during the integration demo](images/companion.png)

```bash
pchi-quilt-companion --rules ./venue-rules.only-pchi      # then open http://127.0.0.1:3200
```

| Row | Shows |
|---|---|
| **Plan** | the scenes in order, and which one is on. A scene that is not in the plan is added when the show enters it. |
| **Gates** | scenes guarded by a transition rule, and whether it would let the show in right now |
| **Departments** | readiness, with the reason. One a rule needs and nobody has heard from is shown as never reported. |
| **Rules fired** | each invariant, with how often it has fired and as what |

Choose a cell to light up what it depends on and see the receipts behind it. The table under the log holds the same content, for a screen reader or
for copying.

**A gate is this page's reading of the rules, not the conductor's verdict.** One that depends on something `GET /state` does not report, such as
tempo, says "Depends".

**The show digest** in the header is a hash of the show, plan, scene and readiness. Two bridged conductors that agree have the same digest, so two
people can compare eight characters over the radio.

## Showing it to others

It listens on this machine only. To open it to the network, set a password first:

```bash
export PCHI_DASHBOARD_PASSWORD=...      # the conductor's; viewers sign in as "operator" with the same one
pchi-quilt-companion --bind 0.0.0.0 --rules ./venue-rules.only-pchi
```

It speaks plain HTTP. Beyond a network you trust, put a reverse proxy with TLS in front.

It has no route that changes anything, and sends the conductor nothing but GETs.

## Changing it

The page is TypeScript on a copy of [quilt-canvas](https://github.com/SuperInstance/quilt-canvas) in `src/quilt/`. `src/fabric.ts` decides what is on the canvas, `src/main.ts`
draws it.

```bash
cd pchi-quilt-companion/web-src
npm ci
npm run dev        # with the companion running on 3200 for its data
npm test && npm run build
```
