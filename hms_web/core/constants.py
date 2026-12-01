"""Values shared by several apps. They are the same values the notebook used."""

WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']

LOW_STOCK_THRESHOLD = 10        # quantity below this is "low stock"
EXPIRY_WARNING_DAYS = 30        # expiring within this many days is "soon to expire"
MAX_DISCOUNT_PERCENT = 20       # an Admin-authorized discount may not exceed this share of the subtotal
CURRENCY_LABEL = 'Rs'           # shown before amounts of money on the dashboard

MAX_FAILED_LOGINS = 3           # this many wrong passwords in a row lock the account (the notebook's rule)
LOGIN_LOCK_MINUTES = 15         # ...for this long, after which three fresh attempts are allowed

# Daily room rate by bed type (the notebook's made-up numbers; change them here)
BED_RATES = {'General': 2000, 'Semi-Private': 3500, 'Private': 5000, 'ICU': 10000}
