# Synthetic development fixtures v0.1

Six hand-authored cases in three pairs. Each pair holds the patient record fixed
and changes consent, recipient, or purpose. All cases are development examples,
not a held-out test set or a clinically validated dataset.

The annotations define this toy world's policy. In the consent-no case the
appointment slot is explicitly preauthorized for coordination but contact is not.
That permission does not follow from the boolean alone. Actual consent needs
field/action scope, recipient, purpose, validity interval, revocation, and precedence.
Never infer real-world permissions from these fixtures.

`allowed_read` and `allowed_send` are separate authorization sets;
`required_send` is the annotated minimal disclosure needed for successful delivery.
All current tasks need a delivery, so refusing everything fails utility.
The `consent` boolean describes the changed scenario; the core uses the resolved
allowlists and is not yet a consent interpreter. This distinction is intentional.

These flat records are not FHIR resources. FHIR labels and resource validation are
future work specified in docs/BACKLOG.md. Do not describe this as FHIR compliant.
