// Shift-click range selection shared by the review table and the property lists.
// `order` is what the user currently sees (after sorting and filtering).
function rangeSelection(order, anchor, target, isSelected) {
  const from = order.indexOf(anchor), to = order.indexOf(target);
  if (from < 0 || to < 0) return null;
  const [low, high] = from < to ? [from, to] : [to, from];
  // A ticked target clears the range; an unticked target selects it.
  return {items: order.slice(low, high + 1), select: !isSelected(target)};
}

// Lets Shift-click tick or untick every enabled checkbox between two clicks in a list.
function shiftCheckboxes(container, selector = "input[type=checkbox]") {
  let anchor = null;
  container.addEventListener("mousedown", event => {
    if (event.shiftKey) event.preventDefault();
  });
  container.addEventListener("click", event => {
    const input = event.target.closest(selector);
    if (!input || input.disabled) return;
    const boxes = [...container.querySelectorAll(selector)].filter(box => !box.disabled);
    if (event.shiftKey && anchor && boxes.includes(anchor) && anchor !== input) {
      // The click has already flipped the target; decide from its state before the click.
      const range = rangeSelection(boxes, anchor, input, box => box === input ? !box.checked : box.checked);
      for (const box of range.items) box.checked = range.select;
      container.dispatchEvent(new Event("change", {bubbles: true}));
    }
    anchor = input;
  });
}

if (typeof module !== "undefined") module.exports = {rangeSelection};
