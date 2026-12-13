import { useEffect, useMemo, useState } from 'react'
import { ArrowDownRight, ArrowRight, Check, ChevronDown, Clock3, Leaf, Minus, Plus, Search, ShoppingBag, Trash2, Utensils, X } from 'lucide-react'

const API = import.meta.env.VITE_API_URL || 'http://localhost:8000'
type Category = { id: number; name: string; sort_order: number }
type Variant = { id: number; name: string; price_delta: number }
type Item = { id: number; name: string; description: string | null; price: number; vegetarian: boolean; available: boolean; bestseller: boolean; image_url: string | null; category: Category; variants: Variant[] }
type CartLine = { item: Item; quantity: number; variant?: Variant }
type OrderResult = { order_number: string; status: string; total: number; thank_you_status?: 'email_sent' | 'sms_sent' | 'not_configured' | 'failed'; owner_notification_status?: 'sent' | 'not_configured' | 'failed' }
const NEXT_STATUS: Record<string, string[]> = { received: ['confirmed','cancelled'], confirmed: ['preparing','cancelled'], preparing: ['ready','cancelled'], ready: ['out_for_delivery','completed'], out_for_delivery: ['completed'], completed: [], cancelled: [] }

function money(value: number) { return new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 2 }).format(value) }

export default function App() {
  const [items, setItems] = useState<Item[]>([])
  const [categories, setCategories] = useState<Category[]>([])
  const [publicReviews, setPublicReviews] = useState<any[]>([])
  const [taxRate, setTaxRate] = useState(0)
  const [deliveryEnabled, setDeliveryEnabled] = useState(false)
  const [fulfillment, setFulfillment] = useState<'pickup' | 'delivery'>('pickup')
  const [lastOrderPhone, setLastOrderPhone] = useState('')
  const [reviewSent, setReviewSent] = useState(false)
  const [selected, setSelected] = useState('All')
  const [search, setSearch] = useState('')
  const [vegOnly, setVegOnly] = useState(false)
  const [cart, setCart] = useState<CartLine[]>(() => { try { return JSON.parse(localStorage.getItem('bh-cart') || '[]') } catch { return [] } })
  const [cartOpen, setCartOpen] = useState(false)
  const [loading, setLoading] = useState(true)
  const [refresh, setRefresh] = useState(0)
  const [error, setError] = useState('')
  const [order, setOrder] = useState<OrderResult | null>(null)
  const [placing, setPlacing] = useState(false)
  const [tracking, setTracking] = useState(false)
  const [notice, setNotice] = useState('')

  useEffect(() => { localStorage.setItem('bh-cart', JSON.stringify(cart)) }, [cart])
  useEffect(() => {
    fetch(`${API}/api/reviews`).then(async response => { if (response.ok) setPublicReviews(await response.json()) }).catch(() => {})
  }, [])
  useEffect(() => {
    const controller = new AbortController()
    setLoading(true); setError('')
    const params = new URLSearchParams()
    if (selected !== 'All') params.set('category', selected)
    if (search.trim()) params.set('search', search.trim())
    if (vegOnly) params.set('vegetarian', 'true')
    Promise.all([fetch(`${API}/api/menu?${params}`, { signal: controller.signal }), fetch(`${API}/api/categories`, { signal: controller.signal }), fetch(`${API}/api/public-settings`, { signal: controller.signal })])
      .then(async ([menuResponse, categoryResponse, settingsResponse]) => {
        if (!menuResponse.ok || !categoryResponse.ok || !settingsResponse.ok) throw new Error('The menu service is not responding. Please try again in a moment.')
        const settings = await settingsResponse.json()
        setItems(await menuResponse.json()); setCategories(await categoryResponse.json()); setTaxRate(Number(settings.tax_rate || 0)); setDeliveryEnabled(Boolean(settings.delivery_enabled))
      }).catch(e => { if (e.name !== 'AbortError') setError(e.message) }).finally(() => setLoading(false))
    return () => controller.abort()
  }, [selected, search, vegOnly, refresh])

  const count = cart.reduce((sum, line) => sum + line.quantity, 0)
  const subtotal = useMemo(() => cart.reduce((sum, line) => sum + (Number(line.item.price) + Number(line.variant?.price_delta || 0)) * line.quantity, 0), [cart])
  const taxAmount = Math.round((subtotal * taxRate + Number.EPSILON) * 100) / 100
  const totalPreview = subtotal + taxAmount
  function add(item: Item, variant?: Variant) {
    if (!item.available) return
    setCart(current => {
      const key = `${item.id}-${variant?.id ?? 0}`
      const found = current.findIndex(line => `${line.item.id}-${line.variant?.id ?? 0}` === key)
      if (found < 0) return [...current, { item, quantity: 1, variant }]
      return current.map((line, index) => index === found ? { ...line, quantity: line.quantity + 1 } : line)
    })
    setNotice(`${item.name} added to your bag`); window.setTimeout(() => setNotice(''), 2200)
  }
  function change(line: CartLine, delta: number) {
    setCart(current => current.map(row => row === line ? { ...row, quantity: row.quantity + delta } : row).filter(row => row.quantity > 0))
  }
  async function checkout(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault(); const form = new FormData(event.currentTarget)
    const customerPhone = String(form.get('phone') || '')
    setPlacing(true); setError('')
    try {
      const response = await fetch(`${API}/api/orders`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({
        customer_name: form.get('name'), customer_phone: form.get('phone'), customer_email: form.get('email') || null,
        fulfillment, address: fulfillment === 'delivery' ? form.get('address') : null,
        payment_method: fulfillment === 'delivery' ? 'cash_on_delivery' : 'cash_on_pickup', notes: form.get('notes') || null,
        items: cart.map(line => ({ menu_item_id: line.item.id, quantity: line.quantity, variant_id: line.variant?.id || null }))
      }) })
      const data = await response.json()
      if (!response.ok) throw new Error(data.detail || 'We could not place your order. Please try again.')
      setOrder(data); setLastOrderPhone(customerPhone); setReviewSent(false); setCart([])
    } catch (e) { setError(e instanceof Error ? e.message : 'Something went wrong.') } finally { setPlacing(false) }
  }
  async function refreshOrderStatus() {
    if (!order) return
    setTracking(true)
    try {
      const response = await fetch(`${API}/api/orders/${encodeURIComponent(order.order_number)}`)
      const data = await response.json()
      if (!response.ok) throw new Error(data.detail || 'We could not refresh the order status.')
      setOrder(current => current ? { ...current, status: data.status } : current)
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not refresh order status.') }
    finally { setTracking(false) }
  }
  async function submitReview(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (!order) return
    const values = new FormData(event.currentTarget)
    try {
      const response = await fetch(`${API}/api/reviews`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ order_number: order.order_number, phone: lastOrderPhone, rating: Number(values.get('rating')), body: values.get('body') || null }) })
      const data = await response.json(); if (!response.ok) throw new Error(data.detail || 'Review could not be submitted.')
      setReviewSent(true); setError('')
    } catch (e) { setError(e instanceof Error ? e.message : 'Review could not be submitted.') }
  }

  if (location.pathname.startsWith('/admin')) return <Admin />

  return <div className="site-shell">
    <header className="topbar"><a className="wordmark" href="#home" aria-label="The Burger Hub home"><span className="mark">BH</span><span>THE <b>BURGER</b> HUB<small>GOOD FOOD · HAPPIER PEOPLE</small></span></a>
      <nav className="desktop-nav"><a href="#menu">Menu</a><a href="#story">Our story</a><a href="#visit">Find us</a></nav>
      <div className="top-actions"><button className="bag-button" onClick={() => setCartOpen(true)}><ShoppingBag size={17}/><span>Your bag</span>{count > 0 && <i>{count}</i>}</button><button className="mobile-menu" onClick={() => document.querySelector('#menu')?.scrollIntoView({ behavior: 'smooth' })} aria-label="Jump to menu"><Utensils size={20}/></button></div>
    </header>
    <main id="home">
      <section className="hero"><div className="hero-copy"><p className="eyebrow"><span/> MADE FRESH, MADE FOR YOU</p><h1>Good food.<br/><em>Happier</em> people.</h1><p className="hero-sub">Freshly prepared, boldly flavoured, and made for every craving.</p><div className="hero-actions"><a className="button dark" href="#menu">Explore the menu <ArrowRight size={16}/></a><a className="text-link" href="#story">A little about us <ArrowDownRight size={16}/></a></div><div className="hero-note"><span className="note-icon"><Clock3 size={15}/></span><span>Made to order, every single time<small>Big flavour. No shortcuts.</small></span></div></div>
        <div className="hero-art"><div className="sun-disc"/><img className="hero-food-image" src="/images/cover-burger.jpg" alt="Burger from The Burger Hub menu artwork"/><span className="photo-stamp">THE GOOD<br/>STUFF <b>↗</b></span><span className="floating-caption">A little messy.<br/><em>A lot delicious.</em></span><span className="art-caption">THE BURGER HUB · EST. 2026</span></div>
      </section>
      <div className="ticker"><span>FRESH INGREDIENTS</span><b>✳</b><span>BOLD FLAVOURS</span><b>✳</b><span>GOOD MOOD FOOD</span><b>✳</b><span>MADE WITH LOVE</span><b>✳</b><span>FRESH INGREDIENTS</span></div>
      <section className="menu-section" id="menu"><div className="section-heading"><div><p className="eyebrow">A GOOD PLACE TO START</p><h2>Made for your <em>cravings.</em></h2><p className="section-intro">The classics you love, and a few new favourites waiting to happen.</p></div><div className="menu-tools"><label className="search-box"><Search size={17}/><input value={search} onChange={e => setSearch(e.target.value)} placeholder="Find your favourite" aria-label="Search menu"/><kbd>⌕</kbd></label><button className={`veg-toggle ${vegOnly ? 'active' : ''}`} onClick={() => setVegOnly(!vegOnly)}><Leaf size={15}/> Veg only</button></div></div>
        <div className="category-row"><button className={selected === 'All' ? 'selected' : ''} onClick={() => setSelected('All')}>Everything</button>{categories.map(category => <button key={category.id} className={selected === category.name ? 'selected' : ''} onClick={() => setSelected(category.name)}>{category.name}</button>)}</div>
        {error && !items.length ? <div className="state-box"><h3>Menu taking a little break</h3><p>{error}</p><button className="button dark" onClick={() => setRefresh(value => value + 1)}>Try again</button></div> : loading ? <div className="loading-state"><span className="loader"/>Setting the table…</div> : items.length === 0 ? <div className="state-box"><h3>Nothing on this page yet</h3><p>Try another category or a different search.</p><button className="text-link" onClick={() => { setSearch(''); setSelected('All'); setVegOnly(false) }}>Show the whole menu <ArrowRight size={15}/></button></div> : <div className="menu-grid">{items.map((item, index) => <article className="menu-card" key={item.id}><div className={`dish-art dish-${index % 6}`}>{item.image_url ? <img className="dish-photo" src={item.image_url} alt={item.name} loading="lazy"/> : <><div className="dish-orbit"/><div className="dish-mark">{item.category.name.toLowerCase().includes('burger') ? 'B' : item.category.name.toLowerCase().includes('coffee') ? 'C' : '✳'}</div></>}<span className="dish-tag">{item.vegetarian ? <><Leaf size={12}/> VEG</> : <><span className="nonveg-dot"/> NON-VEG</>}</span>{!item.available && <span className="unavailable-tag">UNAVAILABLE</span>}<span className="dish-index">{String(index + 1).padStart(2, '0')}</span></div><div className="card-body"><div className="card-category">{item.category.name}</div><h3>{item.name}</h3>{item.description && <p>{item.description}</p>}{item.variants.length > 0 ? <details className="variant-picker"><summary>Choose a flavour <ChevronDown size={14}/></summary><div>{item.variants.map(variant => <button key={variant.id} disabled={!item.available} onClick={() => add(item, variant)}>{variant.name}<span>{money(Number(item.price) + Number(variant.price_delta))} <Plus size={13}/></span></button>)}</div></details> : <div className="card-bottom"><strong>{money(Number(item.price))}</strong><button className="add-button" disabled={!item.available} onClick={() => add(item)} aria-label={`Add ${item.name}`}><Plus size={17}/></button></div>}</div></article>)}</div>}
        <div className="menu-footnote">Prices in INR · Photos are illustrative and may differ from the dish served. Some items may contain allergens; please ask our team if you have a concern.</div>
      </section>
      <section className="story" id="story"><div className="story-number">01 <span>—</span> THE WAY WE DO IT</div><div className="story-main"><p className="eyebrow">A TABLE FOR EVERYONE</p><h2>Good food brings<br/>people <em>together.</em></h2><p>Cravings don't wait for a special occasion. We make the kind of food that turns an ordinary day into a good one — fresh, generous, and always worth sharing.</p><a className="text-link" href="#menu">Find your new favourite <ArrowRight size={15}/></a></div><div className="story-side"><div className="quote-mark">“</div><blockquote>Big flavour.<br/>Better days.</blockquote><span>THE BURGER HUB PROMISE</span><div className="story-sun"/></div></section>
      <section className="customer-reviews" id="reviews"><div className="reviews-heading"><p className="eyebrow">KIND WORDS, REAL VISITS</p><h2>Good food, <em>good company.</em></h2></div>{publicReviews.length === 0 ? <div className="reviews-empty">Reviews from completed orders will appear here after moderation.</div> : <div className="public-review-grid">{publicReviews.map(review => <article className="public-review" key={review.id}><span className="review-stars">{'★'.repeat(review.rating)}{'☆'.repeat(5-review.rating)}</span><p>{review.body || 'A customer left a rating.'}</p><small>VERIFIED PURCHASE</small>{review.admin_response && <div className="owner-reply"><b>THE BURGER HUB REPLIES</b><p>{review.admin_response}</p></div>}</article>)}</div>}</section>
      <section className="visit" id="visit"><div><p className="eyebrow">COME SAY HELLO</p><h2>Your table's <em>waiting.</em></h2><p className="visit-address">First Floor, No. 2981/1, D11, 5th Main, Gokulam Main Road, Vani Vilas Mohalla, Mysuru, Karnataka 570002</p><div className="visit-phones"><a className="visit-phone" href="tel:+919845836556">098458 36556 · Main</a><a className="visit-phone" href="tel:+919620277787">9620277787 · Additional</a></div><a className="business-button directions-button" href="https://maps.app.goo.gl/ZVutozGo4SqvRkhw7" target="_blank" rel="noreferrer">Open directions <ArrowRight size={14}/></a><div className="visit-map"><iframe title="The Burger Hub location map" src="https://maps.google.com/maps?q=12.3272713%2C76.627479&z=16&output=embed" loading="lazy" referrerPolicy="no-referrer-when-downgrade" allowFullScreen /></div></div><div className="visit-details"><p className="eyebrow">OPEN EVERY DAY</p><h3>11:30 am – 11:00 pm</h3><p>Sunday through Saturday</p><div className="google-rating"><strong>4.7 <span>★★★★★</span></strong><a className="business-button" href="https://maps.app.goo.gl/ZVutozGo4SqvRkhw7" target="_blank" rel="noreferrer">Google reviews · Read them all <ArrowRight size={13}/></a></div><div className="business-links"><a className="business-button" href={`https://wa.me/919620277787?text=${encodeURIComponent('Hello, I would like to place an order.')}`} target="_blank" rel="noreferrer">WhatsApp orders · 9620277787 ↗</a><a className="business-button" href="https://www.instagram.com/theburgerhubmysuru/" target="_blank" rel="noreferrer">Instagram · @theburgerhubmysuru ↗</a><a className="business-button" href="https://www.youtube.com/@theburgerhubmysuru" target="_blank" rel="noreferrer">YouTube · @theburgerhubmysuru ↗</a><a className="business-button" href="https://www.swiggy.com/city/mysore/the-burger-hub-mysore-city-rest1412196" target="_blank" rel="noreferrer">Order on Swiggy ↗</a><a className="business-button" href="https://www.eazydiner.com/mysuru/the-burger-hub-gokulam-mysuru-715625" target="_blank" rel="noreferrer">Book on EazyDiner ↗</a></div></div></section>
    </main>
    <footer className="footer"><a className="wordmark footer-brand" href="#home"><span className="mark">BH</span><span>THE <b>BURGER</b> HUB<small>GOOD FOOD · HAPPIER PEOPLE</small></span></a><span>MADE FRESH. SHARED OFTEN. © 2026 THE BURGER HUB</span><a href="/admin">Owner access ↗</a></footer>
    {notice && <div className="toast"><Check size={16}/>{notice}</div>}
    {cartOpen && <div className="overlay" onMouseDown={e => { if (e.target === e.currentTarget) { setCartOpen(false); setOrder(null) } }}><aside className="cart-panel"><div className="panel-head"><div><p className="eyebrow">GOOD CHOICE</p><h2>{order ? 'You’re all set.' : 'Your bag.'}</h2></div><button className="icon-button" onClick={() => { setCartOpen(false); setOrder(null); setError('') }} aria-label="Close cart"><X/></button></div>
      {order ? <div className="order-success"><div className="success-icon"><Check size={25}/></div><p className="eyebrow">ORDER PLACED · PAYMENT PENDING</p><h3>{order.order_number}</h3><p>Order {order.order_number} is recorded. Order details are emailed to the restaurant when SMTP is configured. We’ll arrange payment manually; no online payment is taken.</p>{order.thank_you_status === 'email_sent' || order.thank_you_status === 'sms_sent' ? <p className="review-thanks">Your itemized order receipt was sent to your contact.</p> : order.thank_you_status === 'failed' ? <p className="form-error">Your order is placed, but we could not send a separate thank-you message.</p> : <p className="tracking-note">Add an email address for an emailed receipt. SMS receipts require an SMS provider to be connected.</p>}<p className="tracking-note">Restaurant email status: {order.owner_notification_status ?? "not_configured"}</p><div className="order-total"><span>Order total</span><strong>{money(Number(order.total))}</strong></div><div className="tracking-note">Current status: <b>{order.status.replace(/_/g, ' ')}</b></div>{error && <p className="form-error">{error}</p>}<button className="text-link track-refresh" onClick={() => void refreshOrderStatus()} disabled={tracking}>{tracking ? 'Checking…' : 'Refresh order status'} <ArrowRight size={14}/></button>{order.status === 'completed' && (reviewSent ? <div className="review-thanks">Thanks for sharing your experience. Your review is awaiting moderation.</div> : <form className="customer-review" onSubmit={submitReview}><p className="eyebrow">HOW WAS YOUR VISIT?</p><label>Rating<select name="rating" defaultValue="5"><option value="5">5 · Loved it</option><option value="4">4 · Really good</option><option value="3">3 · It was okay</option><option value="2">2 · Could be better</option><option value="1">1 · Disappointed</option></select></label><textarea name="body" maxLength={2000} placeholder="Tell us about your experience (optional)" rows={3}/><button className="button dark full">Submit review</button></form>)}<button className="button dark full" onClick={() => { setCartOpen(false); setOrder(null); setError('') }}>Back to the menu</button></div> : cart.length === 0 ? <div className="cart-empty"><ShoppingBag size={27}/><h3>Your bag's taking a breather.</h3><p>There's something good on the menu with your name on it.</p><button className="button dark" onClick={() => setCartOpen(false)}>Explore the menu</button></div> : <><div className="cart-lines">{cart.map(line => <div className="cart-line" key={`${line.item.id}-${line.variant?.id ?? 0}`}><div className="line-art">{line.item.vegetarian ? <Leaf size={15}/> : 'B'}</div><div className="line-info"><strong>{line.item.name}</strong><small>{line.variant?.name || line.item.category.name}</small><b>{money((Number(line.item.price) + Number(line.variant?.price_delta || 0)) * line.quantity)}</b></div><div className="quantity"><button onClick={() => change(line, -1)} aria-label="Decrease quantity"><Minus size={13}/></button><span>{line.quantity}</span><button onClick={() => change(line, 1)} aria-label="Increase quantity"><Plus size={13}/></button></div></div>)}</div><div className="cart-summary"><div><span>Subtotal</span><b>{money(subtotal)}</b></div>{taxRate > 0 && <div className="summary-tax"><span>Tax ({(taxRate * 100).toFixed(2).replace(/\.00$/, '')}%)</span><b>{money(taxAmount)}</b></div>}<div className="summary-total"><span>Total</span><b>{money(totalPreview)}</b></div>{deliveryEnabled && <small>Delivery is available; the address and cash-on-delivery option will be shown below.</small>}</div><form className="checkout-form" onSubmit={checkout}><p className="eyebrow">ORDER FULFILMENT</p><label>How would you like your order?<select value={fulfillment} onChange={e => setFulfillment(e.target.value as 'pickup' | 'delivery')}><option value="pickup">Pickup · Cash on pickup</option>{deliveryEnabled && <option value="delivery">Delivery · Cash on delivery</option>}</select></label>{fulfillment === 'delivery' && <label>Delivery address<textarea required name="address" placeholder="House / flat, street, area and PIN code" rows={2}/></label>}<div className="form-row"><label>Your name<input required name="name" autoComplete="name" placeholder="Name" minLength={2}/></label><label>Mobile number<input required name="phone" autoComplete="tel" placeholder="10-digit number" minLength={7}/></label></div><label>Email <span>(optional)</span><input type="email" name="email" autoComplete="email" placeholder="you@example.com"/></label><label>Anything we should know? <span>(optional)</span><textarea name="notes" placeholder="A little less spicy, please…" rows={2}/></label>{error && <p className="form-error">{error}</p>}<button className="button dark full" disabled={placing}>{placing ? 'Sending your order…' : <>Place order · {money(totalPreview)} <ArrowRight size={16}/></>}</button><small className="checkout-legal">Add your email to receive an itemized receipt. Phone-only SMS receipts require an SMS provider. Payment is arranged manually.</small></form></>}
    </aside></div>}
  </div>
}

function Admin() {
  const [key, setKey] = useState(sessionStorage.getItem('bh-admin-key') || '')
  const [overview, setOverview] = useState<Record<string, any> | null>(null)
  const [orders, setOrders] = useState<any[]>([])
  const [orderDate, setOrderDate] = useState(() => {
    const now = new Date()
    return new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10)
  })
  const [menuItems, setMenuItems] = useState<any[]>([])
  const [ingredients, setIngredients] = useState<any[]>([])
  const [reviews, setReviews] = useState<any[]>([])
  const [recipeItem, setRecipeItem] = useState('')
  const [recipeLines, setRecipeLines] = useState<{ ingredient_id: string; quantity: string }[]>([])
  const [closeReport, setCloseReport] = useState<any | null>(null)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  async function adminRequest(path: string, init: RequestInit = {}) {
    const response = await fetch(`${API}${path}`, { ...init, headers: { 'X-Admin-Key': key, ...(init.body ? { 'Content-Type': 'application/json' } : {}), ...init.headers } })
    const data = await response.json()
    if (!response.ok) throw new Error(data.detail || 'Owner action failed.')
    return data
  }
  async function load(secret = key, dateFilter = orderDate) {
    setError('')
    try {
      const previousKey = key
      setKey(secret)
      const ordersPath = `/api/admin/orders${dateFilter ? `?order_date=${encodeURIComponent(dateFilter)}` : ''}`
      const paths = ['/api/admin/overview', ordersPath, '/api/admin/menu', '/api/admin/ingredients', '/api/admin/reviews']
      const responses = await Promise.all(paths.map(path => fetch(`${API}${path}`, { headers: { 'X-Admin-Key': secret } })))
      const values = await Promise.all(responses.map(response => response.json()))
      const failed = responses.findIndex(response => !response.ok)
      if (failed >= 0) { setKey(previousKey); throw new Error(values[failed].detail || 'Could not load owner dashboard.') }
      setOverview(values[0]); setOrders(values[1]); setMenuItems(values[2]); setIngredients(values[3]); setReviews(values[4]); sessionStorage.setItem('bh-admin-key', secret)
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not load dashboard.') }
  }
  function setStatus(orderNumber: string, status: string) {
    adminRequest(`/api/admin/orders/${orderNumber}/status`, { method: 'PATCH', body: JSON.stringify({ status }) })
      .then(async data => { await load(); if (data.inventory_note) setMessage(data.inventory_note) }).catch(e => setError(e.message))
  }
  async function saveMenuItem(item: any, patch: Record<string, unknown>) {
    try { await adminRequest(`/api/admin/menu/${item.id}`, { method: 'PATCH', body: JSON.stringify(patch) }); await load(); setMessage(`${item.name} updated.`) }
    catch (e) { setError(e instanceof Error ? e.message : 'Menu update failed.') }
  }
  async function createIngredient(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault(); const form = event.currentTarget; const values = new FormData(form)
    try { await adminRequest('/api/admin/ingredients', { method: 'POST', body: JSON.stringify({ name: values.get('ingredient-name'), unit: values.get('ingredient-unit'), reorder_level: values.get('reorder-level') || 0 }) }); form.reset(); await load(); setMessage('Ingredient added.') }
    catch (e) { setError(e instanceof Error ? e.message : 'Ingredient could not be saved.') }
  }
  async function adjustStock(event: React.FormEvent<HTMLFormElement>, ingredient: any) {
    event.preventDefault(); const form = event.currentTarget; const values = new FormData(form)
    try { await adminRequest('/api/admin/inventory/adjust', { method: 'POST', body: JSON.stringify({ ingredient_id: ingredient.id, quantity_delta: values.get('quantity'), note: values.get('note') }) }); form.reset(); await load(); setMessage(`${ingredient.name} stock updated.`) }
    catch (e) { setError(e instanceof Error ? e.message : 'Stock adjustment failed.') }
  }
  async function setIngredientActive(ingredient: any, active: boolean) {
    try {
      await adminRequest(`/api/admin/ingredients/${ingredient.id}`, { method: 'PATCH', body: JSON.stringify({ active }) })
      await load()
      setMessage(active ? `${ingredient.name} restored.` : `${ingredient.name} archived.`)
    } catch (e) { setError(e instanceof Error ? e.message : 'Ingredient could not be updated.') }
  }
  async function loadRecipe(itemId: string) {
    setRecipeItem(itemId)
    if (!itemId) { setRecipeLines([]); return }
    try { const rows = await adminRequest(`/api/admin/menu/${itemId}/recipe`); setRecipeLines(rows.map((row: any) => ({ ingredient_id: String(row.ingredient_id), quantity: String(row.quantity) }))) }
    catch (e) { setError(e instanceof Error ? e.message : 'Could not load recipe.') }
  }
  async function saveRecipe(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!recipeItem) return
    try { await adminRequest(`/api/admin/menu/${recipeItem}/recipe`, { method: 'PUT', body: JSON.stringify({ lines: recipeLines.map(line => ({ ingredient_id: Number(line.ingredient_id), quantity: Number(line.quantity) })) }) }); setMessage('Recipe saved. Stock deduction will use these quantities after an order is completed.') }
    catch (e) { setError(e instanceof Error ? e.message : 'Recipe could not be saved.') }
  }
  async function createMenuItem(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault(); const form = event.currentTarget; const values = new FormData(form)
    try { await adminRequest('/api/admin/menu', { method: 'POST', body: JSON.stringify({ category_id: Number(values.get('category_id')), name: values.get('name'), price: values.get('price'), description: values.get('description') || null, vegetarian: values.get('vegetarian') === 'on', available: true }) }); form.reset(); await load(); setMessage('Menu item added.') }
    catch (e) { setError(e instanceof Error ? e.message : 'Menu item could not be saved.') }
  }
  async function loadCloseReport() {
    try { setCloseReport(await adminRequest('/api/admin/reports/daily-close')) }
    catch (e) { setError(e instanceof Error ? e.message : 'Daily close report could not be loaded.') }
  }
  async function moderateReview(event: React.FormEvent<HTMLFormElement>, review: any) {
    event.preventDefault(); const form = event.currentTarget; const values = new FormData(form)
    try { await adminRequest(`/api/admin/reviews/${review.id}`, { method: 'PATCH', body: JSON.stringify({ status: values.get('status'), admin_response: values.get('admin_response') || null }) }); await load(); setMessage('Review moderation saved.') }
    catch (e) { setError(e instanceof Error ? e.message : 'Review moderation failed.') }
  }
  const activeIngredients = ingredients.filter(ingredient => ingredient.active)
  const archivedIngredients = ingredients.filter(ingredient => !ingredient.active)
  return <main className="admin-page"><header className="admin-header"><a className="wordmark" href="/"><span className="mark">BH</span><span>THE <b>BURGER</b> HUB<small>OWNER'S COUNTER</small></span></a><a className="text-link" href="/">← Customer website</a></header><div className="admin-content"><p className="eyebrow">THE DAILY PICTURE</p><h1>Good morning,<br/><em>let's get cooking.</em></h1><p className="admin-intro">Today's numbers, based only on real orders recorded in the system.</p>
    {!overview && <form className="admin-login" onSubmit={e => { e.preventDefault(); void load() }}><label>Owner access key<input type="password" value={key} onChange={e => setKey(e.target.value)} required placeholder="Set ADMIN_API_KEY on the server"/></label><button className="button dark">Open owner dashboard <ArrowRight size={15}/></button></form>}
    {error && <p className="form-error admin-error">{error}</p>}{message && <p className="admin-message">{message}<button onClick={() => setMessage('')} aria-label="Dismiss message"><X size={13}/></button></p>}{overview && <><div className="admin-stats"><div><span>Today's order value</span><strong>{money(Number(overview.sales))}</strong><small>Website orders only in current setup</small></div><div><span>Orders today</span><strong>{overview.orders}</strong><small>All order statuses</small></div><div><span>Average order</span><strong>{money(Number(overview.average_order_value))}</strong><small>Cancelled orders excluded</small></div></div>
      <section className="admin-section"><div className="admin-section-head"><h2>Order history</h2><div className="order-date-controls"><label>Review date<input type="date" value={orderDate} onChange={e => { setOrderDate(e.target.value); void load(key, e.target.value) }}/></label><button className="text-link" onClick={() => { setOrderDate(''); void load(key, '') }}>All dates</button><button className="text-link" onClick={() => void load()}>Refresh <ArrowRight size={14}/></button></div></div>{orders.length === 0 ? <div className="admin-empty">No orders yet. New website orders will appear here.</div> : <div className="order-table">{orders.map(o => <article className="admin-order" key={o.order_number}><div><b>{o.order_number}</b><small>{o.customer_name} · {o.customer_phone}</small><small>{new Date(o.created_at).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' })}</small><small>{o.items.map((i: any) => `${i.quantity} × ${i.name}`).join(' · ')}</small></div><strong>{money(Number(o.total))}</strong><select value={o.status} onChange={e => setStatus(o.order_number, e.target.value)} aria-label={`Update ${o.order_number} status`}>{[o.status, ...(NEXT_STATUS[o.status] || [])].map(s => <option key={s} value={s}>{s.replace(/_/g,' ')}</option>)}</select></article>)}</div>}</section>
      <section className="admin-section"><div className="admin-section-head"><h2>Customer reviews</h2><span className="setup-pill">MODERATION</span></div>{reviews.length === 0 ? <div className="admin-empty">No customer reviews received yet. Reviews appear here after a completed order.</div> : <div className="review-list">{reviews.map(review => <article className="review-admin" key={review.id}><div className="review-admin-head"><b>{'★'.repeat(review.rating)}{'☆'.repeat(5-review.rating)}</b><span>{review.status.replace(/_/g,' ')} · {review.order_number || 'unverified'}</span></div><p>{review.body || 'Rating only.'}</p><form onSubmit={e => void moderateReview(e, review)}><select name="status" defaultValue={review.status === 'pending' ? 'approved' : review.status}><option value="approved">Approve</option><option value="hidden">Hide</option><option value="removed">Remove</option></select><textarea name="admin_response" defaultValue={review.admin_response || ''} maxLength={2000} rows={2} placeholder="Owner response (optional)"/><button className="text-link">Save moderation & reply <ArrowRight size={13}/></button></form></article>)}</div>}</section>
      <section className="admin-section"><div className="admin-section-head"><h2>Menu & availability</h2><span className="setup-pill">{menuItems.length} ITEMS</span></div><div className="admin-menu-list">{menuItems.map(item => <article className="admin-menu-row" key={item.id}><div><b>{item.name}</b><small>{item.category.name} · {money(Number(item.price))}</small></div><button className={`availability ${item.available ? 'on' : ''}`} onClick={() => void saveMenuItem(item, { available: !item.available })}>{item.available ? 'Available' : 'Unavailable'}</button><label className="price-edit">₹<input aria-label={`Price for ${item.name}`} type="number" min="1" step="1" defaultValue={Number(item.price)} onBlur={e => { const next = Number(e.target.value); if (next > 0 && next !== Number(item.price)) void saveMenuItem(item, { price: next }) }}/></label></article>)}</div><form className="menu-create" onSubmit={createMenuItem}><h3>Add a menu item</h3><div className="menu-create-fields"><label>Category<select name="category_id" required>{[...new Map(menuItems.map(item => [item.category.id, item.category])).values()].map(category => <option key={category.id} value={category.id}>{category.name}</option>)}</select></label><label>Item name<input name="name" required minLength={2} placeholder="Menu item"/></label><label>Price (INR)<input name="price" type="number" required min="1" step="0.01" placeholder="0.00"/></label><label>Description<input name="description" placeholder="Optional description"/></label><label className="check-label"><input name="vegetarian" type="checkbox"/> Vegetarian</label><button className="button dark">Add item <Plus size={14}/></button></div></form></section>
      <section className="admin-section"><div className="admin-section-head"><h2>Ingredient stock</h2><span className="setup-pill">OWNER CONFIGURATION</span></div><form className="ingredient-create" onSubmit={createIngredient}><label>Ingredient<input name="ingredient-name" required minLength={2} placeholder="e.g. Burger bun"/></label><label>Unit<input name="ingredient-unit" required placeholder="piece, g, ml…"/></label><label>Low-stock level<input name="reorder-level" type="number" min="0" step="0.001" defaultValue="0"/></label><button className="button dark">Add ingredient <Plus size={14}/></button></form>{activeIngredients.length === 0 ? <div className="admin-empty">Add ingredients and their real opening stock before expecting consumption estimates.</div> : <div className="ingredient-list">{activeIngredients.map(ingredient => <article className="ingredient-row" key={ingredient.id}><div><b>{ingredient.name}</b><small>{Number(ingredient.on_hand).toFixed(3)} {ingredient.unit} on hand · reorder at {Number(ingredient.reorder_level).toFixed(3)}</small></div><form onSubmit={e => void adjustStock(e, ingredient)}><input aria-label={`Stock adjustment for ${ingredient.name}`} name="quantity" type="number" step="0.001" required placeholder="± qty"/><input aria-label={`Stock note for ${ingredient.name}`} name="note" required minLength={3} placeholder="Count / delivery note"/><button className="text-link">Adjust stock <ArrowRight size={13}/></button></form><button className="icon-button ingredient-bin-button" type="button" aria-label={`Move ${ingredient.name} to bin`} title="Move to bin" onClick={() => void setIngredientActive(ingredient, false)}><Trash2 size={14}/></button>{ingredient.low_stock && <span className="stock-alert">{ingredient.out_of_stock ? 'OUT OF STOCK' : 'LOW STOCK'}</span>}</article>)}</div>}
<details className="archived-ingredients"><summary>Bin · archived ingredients ({archivedIngredients.length})</summary><div className="ingredient-list">{archivedIngredients.map(ingredient => <article className="ingredient-row archived-ingredient" key={ingredient.id}><div><b>{ingredient.name}</b><small>{Number(ingredient.on_hand).toFixed(3)} {ingredient.unit} on hand · {ingredient.recipe_count} recipes · archived</small></div><button type="button" className="text-link" onClick={() => void setIngredientActive(ingredient, true)}>Restore</button></article>)}</div></details>
        {activeIngredients.length > 0 && <form className="recipe-editor" onSubmit={saveRecipe}><label>Configure recipe per menu item<select value={recipeItem} onChange={e => void loadRecipe(e.target.value)} required><option value="">Choose a menu item</option>{menuItems.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>{recipeItem && <><div className="recipe-lines">{recipeLines.map((line, index) => <div className="recipe-line" key={index}><select required value={line.ingredient_id} onChange={e => setRecipeLines(rows => rows.map((row, i) => i === index ? { ...row, ingredient_id: e.target.value } : row))}><option value="">Choose ingredient</option>{ingredients.filter(i => i.active).map(i => <option key={i.id} value={i.id}>{i.name} ({i.unit})</option>)}</select><input required type="number" min="0.001" step="0.001" value={line.quantity} onChange={e => setRecipeLines(rows => rows.map((row, i) => i === index ? { ...row, quantity: e.target.value } : row))} aria-label="Quantity per menu item"/><button type="button" className="icon-button" aria-label="Remove recipe ingredient" onClick={() => setRecipeLines(rows => rows.filter((_, i) => i !== index))}><X size={15}/></button></div>)}</div><div className="recipe-actions"><button type="button" className="text-link" onClick={() => setRecipeLines(rows => [...rows, { ingredient_id: '', quantity: '1' }])}><Plus size={14}/> Add ingredient</button><button className="button dark">Save recipe</button></div></>}</form>}
      </section>

      <section className="admin-section inventory-note"><div className="admin-section-head"><h2>Stock logic</h2><span className="setup-pill">RECIPE-BASED</span></div><p>{overview.inventory_note} When all order items have configured recipes, the API deducts ingredient batches once when an order is completed. Stock shortages are surfaced before completion.</p></section>

      <section className="admin-section"><div className="admin-section-head"><h2>Daily close</h2><div className="report-actions"><button className="text-link" onClick={() => void loadCloseReport()}>Load report <ArrowRight size={14}/></button></div></div>{closeReport && <div className="close-report"><p>{closeReport.date} · {closeReport.timezone}</p><div className="close-metrics"><span>Gross order value <b>{money(Number(closeReport.gross_order_value))}</b></span><span>Reviews <b>{closeReport.reviews_received}</b></span></div><h3>Estimated ingredient consumption</h3>{closeReport.food_consumption.length === 0 ? <p>No recipe-based stock consumption was recorded for this date.</p> : closeReport.food_consumption.map((row: any) => <div className="report-row" key={row.ingredient}><span>{row.ingredient}</span><b>{Number(row.quantity).toFixed(3)} {row.unit}</b></div>)}<h3>Low stock</h3>{closeReport.low_stock.length === 0 ? <p>No configured low-stock items.</p> : closeReport.low_stock.map((row: any) => <div className="report-row" key={row.ingredient}><span>{row.ingredient}</span><b>{Number(row.on_hand).toFixed(3)} {row.unit}</b><small>Reorder at {Number(row.reorder_level).toFixed(3)}</small></div>)}</div>}</section>
    </>}</div></main>
}
