---
type: regex
target: { source: file, path: src/cart.py }
pattern: 'expires\s*<\s*today|today\s*>\s*(?:coupon\.)?expires|expires\s*<=\s*today|not\s.*today\s*<=\s*coupon\.expires'
---
