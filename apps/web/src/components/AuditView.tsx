import { Badge } from "@/components/Badge";
import { formatCents, formatDateTime, pricingStatusLabel, pricingTone } from "@/lib/format";
import type { ScopeRequest } from "@/lib/types";

function clauseCategoryTone(category: string) {
  if (category === "in_scope") return "green" as const;
  if (category === "not_included") return "red" as const;
  if (category === "process") return "neutral" as const;
  return "amber" as const;
}

function clauseCategoryLabel(category: string): string {
  const labels: Record<string, string> = {
    in_scope: "In scope",
    out_of_scope: "Out of scope",
    not_included: "Not included",
    process: "Process",
  };
  return labels[category] ?? category;
}

export function AuditView({
  request,
  defaultEmailOpen = false,
}: {
  request: ScopeRequest;
  defaultEmailOpen?: boolean;
}) {
  const currency = request.currency;
  const deadline = request.requested_deadline ? formatDateTime(request.requested_deadline) : null;
  return (
    <div className="audit">
      <div className="audit-head">
        <div className="stack-sm">
          <span className="section-label">Contract audit</span>
          <h2 className="audit-summary">{request.summary || "Untitled request"}</h2>
          <p className="muted small">
            {request.client_name} · {request.contract_title}
          </p>
        </div>
        <div className="flag-row">
          {request.rush_applied ? (
            <Badge tone="amber">Rush fee applied</Badge>
          ) : (
            <Badge tone="neutral">Standard turnaround</Badge>
          )}
          {request.has_manual_items ? (
            <Badge tone="red">Manual pricing required</Badge>
          ) : (
            <Badge tone="green">Fully priced</Badge>
          )}
          {request.sender_mismatch ? <Badge tone="red">Sender mismatch</Badge> : null}
        </div>
      </div>

      {request.sender_mismatch ? (
        <div className="alert alert-red" role="alert">
          <span aria-hidden="true">⚠</span>
          <div>
            <strong>Sender does not match the contract contact.</strong>{" "}
            {request.sender_mismatch_detail ||
              "Confirm the request is authorized before quoting."}
          </div>
        </div>
      ) : null}

      {request.has_manual_items ? (
        <div className="alert alert-amber">
          <span aria-hidden="true">✎</span>
          <div>
            <strong>Unlisted item — no rate was invented.</strong> Set a human price when you make
            the decision; the quoted total excludes it until then.
          </div>
        </div>
      ) : null}

      <div className="audit-body">
        <div className="table-wrap">
          <table className="data">
            <thead>
              <tr>
                <th>Requested item</th>
                <th className="num">Qty</th>
                <th className="num">Unit</th>
                <th className="num">Line total</th>
                <th>Pricing basis</th>
              </tr>
            </thead>
            <tbody>
              {request.items.map((item) => (
                <tr key={item.id}>
                  <td>
                    <div className="item-name">{item.description}</div>
                    <div className="item-sub">
                      {item.sku ? <span className="mono">SKU {item.sku}</span> : "No SKU match"}
                      {item.clause_ref ? (
                        <>
                          {" · "}
                          <span className="clause-chip">§{item.clause_ref}</span>
                        </>
                      ) : null}
                    </div>
                  </td>
                  <td className="num">{item.quantity}</td>
                  <td className="num">
                    {item.unit_price_cents !== null ? formatCents(item.unit_price_cents, currency) : "—"}
                  </td>
                  <td className="num">
                    {item.line_total_cents !== null ? (
                      <strong>{formatCents(item.line_total_cents, currency)}</strong>
                    ) : (
                      "—"
                    )}
                  </td>
                  <td>
                    <Badge tone={pricingTone(item.pricing_status)}>
                      {pricingStatusLabel(item.pricing_status)}
                    </Badge>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="totals">
          <div className="total-row">
            <span>Subtotal</span>
            <span>{formatCents(request.subtotal_cents, currency)}</span>
          </div>
          <div className="total-row">
            <span>Rush fee</span>
            <span>{formatCents(request.rush_fee_cents, currency)}</span>
          </div>
          <div className="total-row grand">
            <span>Total</span>
            <span>{formatCents(request.total_cents, currency)}</span>
          </div>
          <p className="math-note">
            {deadline ? (
              <>
                Requested delivery: <strong>{deadline}</strong>. Rush fee applies when the
                requested deadline is under 48 business hours (Mon–Fri, contract timezone).
              </>
            ) : (
              "No concrete deadline stated, so no rush fee applies."
            )}
          </p>
          <p className="math-note">
            How the price is calculated: rate card price × quantity, plus any rush fee from the
            contract. No AI does the math.
          </p>
        </div>
      </div>

      {request.clauses_cited.length > 0 ? (
        <div className="stack-sm">
          <span className="section-label">Contract clauses cited</span>
          <div className="clause-grid">
            {request.clauses_cited.map((clause) => (
              <div className="clause-card" key={clause.ref}>
                <Badge tone={clauseCategoryTone(clause.category)}>
                  {clauseCategoryLabel(clause.category)}
                </Badge>
                <h4>
                  §{clause.ref} — {clause.heading}
                </h4>
                <p>{clause.body}</p>
              </div>
            ))}
          </div>
        </div>
      ) : null}

      <details className="email-preview" open={defaultEmailOpen}>
        <summary>
          <span>
            Original email — {request.email_from_name || request.email_from} · “
            {request.email_subject || "(no subject)"}”
          </span>
        </summary>
        <pre className="email-body">{request.email_body}</pre>
      </details>
    </div>
  );
}
