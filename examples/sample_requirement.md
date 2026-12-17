# Sample input

**Feature:** Checkout payment

**Requirement:** As a customer, I want to pay for my cart by card at checkout so
that my order is confirmed. The total must include taxes and delivery.
Payment errors must be shown clearly.

**Acceptance criteria:**

- Valid card payment confirms the order and issues a receipt
- Declined card shows an error and does not create an order
- Checkout total includes taxes and delivery correctly
- Submitting payment twice does not charge the customer twice
