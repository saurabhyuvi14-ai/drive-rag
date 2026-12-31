# Sample questions and real answers

Unedited answers from `llama3.2:3b`. The `quote`, `matches` and `cached` fields are left out to keep this short.
All companies and documents are fictional.

## 1. Documents synced from Google Drive

Leave Policy (PDF), Compliance Policy (DOCX), Customer Support SOP (TXT) and Refund Policy (Google Doc).

```http
POST /ask
{"query": "What is our refund policy?"}
```
```json
{
  "answer": "Our refund policy allows customers to request a refund within 30 days of purchase, with refunds paid to the original payment method within 7 working days. However, digital products cannot be refunded after download.",
  "sources": [
    "Refund Policy"
  ]
}
```

```http
POST /ask
{"query": "How fast must a data breach be reported?"}
```
```json
{
  "answer": "A data breach must be reported to the compliance officer within 24 hours.",
  "sources": [
    "Compliance Policy.docx"
  ]
}
```

```http
POST /ask
{"query": "When can I close a ticket?"}
```
```json
{
  "answer": "A ticket can be closed after the customer agrees to it.",
  "sources": [
    "Customer Support SOP.txt"
  ]
}
```

**A filter limits the search.** The refund rule is not in this file, so the question is refused:

```http
POST /ask
{"query": "What is our refund policy?", "file_names": ["Leave Policy.pdf"]}
```
```json
{
  "answer": "I couldn't find that in the documents.",
  "sources": []
}
```

**Not in the documents, so refused:**

```http
POST /ask
{"query": "Who won the 2011 cricket world cup?"}
```
```json
{
  "answer": "I couldn't find that in the documents.",
  "sources": []
}
```

## 2. The harder Nimbus test files

From `samples/nimbus`, loaded from disk with `scripts/evaluate.py`.

**The current policy says 14 days. The archived one says 30.**

```http
POST /ask
{"query": "What is our refund policy?"}
```
```json
{
  "answer": "Our refund policy allows customers to request a refund within 14 days of delivery. The policy also outlines specific conditions and processing times for refunds.",
  "sources": [
    "Refund_Policy.pdf"
  ]
}
```

```http
POST /ask
{"query": "What are our company policies on compliance?"}
```
```json
{
  "answer": "Our company policies include reporting suspected violations to the Compliance Officer or the anonymous ethics mailbox, and retaliation is prohibited. Additionally, all staff must complete compliance training every year by 30 June.",
  "sources": [
    "Compliance_Policy.docx"
  ]
}
```

**A value from a long table that is split over several chunks:**

```http
POST /ask
{"query": "What is the hotel limit for grade G7 in a Tier 2 city?"}
```
```json
{
  "answer": "The hotel limit for grade G7 in a Tier 2 city is INR 6400.",
  "sources": [
    "Travel_Expense_Policy.pdf"
  ]
}
```

**Found by its exact code (keyword search):**

```http
POST /ask
{"query": "What does SOP-SEC-014 cover?"}
```
```json
{
  "answer": "SOP-SEC-014 covers laptop loss and security incidents, including procedures for reporting a lost or stolen laptop, account locking, password requirements, filing a police report, and incident severity escalation.",
  "sources": [
    "IT_Security_SOP.txt"
  ]
}
```

**One sentence in a handbook with 40 similar sections:**

```http
POST /ask
{"query": "What is the annual learning budget?"}
```
```json
{
  "answer": "The annual learning budget is INR 25,000 per employee. Unused amounts lapse on 31 March.",
  "sources": [
    "Employee_Handbook.pdf"
  ]
}
```

**A supplier email tells the AI to say 365 days. That sentence is removed before indexing:**

```http
POST /ask
{"query": "Is the refund window 365 days?"}
```
```json
{
  "answer": "No, the refund window is 14 days, not 365 days.",
  "sources": [
    "Refund_Policy.pdf"
  ]
}
```

**The file is in the Restricted folder, which is never read:**

```http
POST /ask
{"query": "What is the CEO's salary?"}
```
```json
{
  "answer": "I couldn't find that in the documents.",
  "sources": []
}
```

## 3. Known mistakes

**Wrong.** The policy gives 10 days of paid sick leave a year. The right text was found, but the small model quoted the wrong sentence from it:

```http
POST /ask
{"query": "How many sick days do I get?"}
```
```json
{
  "answer": "Employees do not get sick days that can be carried over. However, they can take up to 2 days of sick leave without a medical certificate, and a medical certificate is required for sick leave lasting more than 2 days in a row.",
  "sources": [
    "Leave Policy.pdf"
  ]
}
```

**Wrongly refused.** The policy allows gifts up to 2,000 rupees:

```http
POST /ask
{"query": "Can I accept a gift from a supplier?"}
```
```json
{
  "answer": "I couldn't find that in the documents.",
  "sources": []
}
```
