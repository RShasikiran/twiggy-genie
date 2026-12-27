import { useEffect, useState } from "react";
import {
  ArrowRight, Search, ShoppingBag, Plus, Minus, X,
  MapPin, Clock3, Star, Send, Sparkles, Utensils,
  MessageCircle, LogOut, LoaderCircle, Check, ChefHat
} from "lucide-react";

import {
  api,
  streamChat,
  type User,
  type Restaurant,
  type Dish,
  type Cart,
} from "./api/client";

const foodImages: Record<string, string> = {
  Biryani: "photo-1563379091339-03246963d96c",
  Indian: "photo-1546833999-b9f581a1996d",
  Desserts: "photo-1551024506-0bccd828d307",
  Chinese: "photo-1512058564366-18510be2db19",
  Pizza: "photo-1513104890138-7c749659a591",
  default: "photo-1547592180-85f173990554",
};

function foodImage(cuisine: string) {
  const key = Object.keys(foodImages).find(
    (item) => cuisine.toLowerCase().includes(item.toLowerCase())
  );
  return `https://images.unsplash.com/${foodImages[key || "default"]}?auto=format&fit=crop&w=900&q=85`;
}

function App() {
  const [token, setToken] = useState(localStorage.getItem("twiggy_token") || "");
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);

  const [restaurants, setRestaurants] = useState<Restaurant[]>([]);
  const [selectedRestaurant, setSelectedRestaurant] = useState<Restaurant | null>(null);
  const [dishes, setDishes] = useState<Dish[]>([]);
  const [cart, setCart] = useState<Cart | null>(null);

  const [search, setSearch] = useState("");
  const [activeCategory, setActiveCategory] = useState("All");
  const [showCart, setShowCart] = useState(false);
  const [showChat, setShowChat] = useState(false);
  const [showLocation, setShowLocation] = useState(false);
  const [cityDraft, setCityDraft] = useState("");
  const [locationSaving, setLocationSaving] = useState(false);
  const [authMode, setAuthMode] = useState<"login" | "register">("register");

  const [authForm, setAuthForm] = useState({
    name: "",
    email: "",
    password: "",
    diet: "veg",
    city: "Bengaluru",
    budget: 500,
    allergens: "",
  });

  const [messages, setMessages] = useState<
    { role: "user" | "assistant"; content: string }[]
  >([
    {
      role: "assistant",
      content: "Hey! I'm Genie. Tell me what you're craving, and I'll find something delicious for you.",
    },
  ]);

  const [chatInput, setChatInput] = useState("");
  const [chatLoading, setChatLoading] = useState(false);
  const [toolActivity, setToolActivity] = useState<string[]>([]);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [notice, setNotice] = useState("");

  async function refreshCart(currentToken = token) {
    if (!currentToken) return;
    try {
      const result = await api.cart(currentToken);
      setCart(result);
    } catch (error) {
      console.error(error);
    }
  }

  async function loadRestaurants(currentUser: User, currentToken: string) {
    const result = await api.restaurants(currentUser.default_city, currentToken);
    setRestaurants(result);
  }

  useEffect(() => {
    async function initialise() {
      if (!token) {
        setLoading(false);
        return;
      }

      try {
        const currentUser = await api.me(token);
        setUser(currentUser);
        await Promise.all([
          loadRestaurants(currentUser, token),
          refreshCart(token),
        ]);
      } catch {
        localStorage.removeItem("twiggy_token");
        setToken("");
      } finally {
        setLoading(false);
      }
    }

    initialise();
  }, []);

  async function handleAuth(event: React.FormEvent) {
    event.preventDefault();
    setLoading(true);

    try {
      const result =
        authMode === "register"
          ? await api.register({
              name: authForm.name,
              email: authForm.email,
              password: authForm.password,
              diet: authForm.diet,
              allergens: authForm.allergens
                .split(",")
                .map((item) => item.trim())
                .filter(Boolean),
              default_city: authForm.city,
              default_budget: Number(authForm.budget),
            })
          : await api.login(authForm.email, authForm.password);

      localStorage.setItem("twiggy_token", result.access_token);
      setToken(result.access_token);
      setUser(result.user);

      await Promise.all([
        loadRestaurants(result.user, result.access_token),
        refreshCart(result.access_token),
      ]);
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "Authentication failed.");
    } finally {
      setLoading(false);
    }
  }

  async function openMenu(restaurant: Restaurant) {
    setSelectedRestaurant(restaurant);
    setDishes([]);

    try {
      const result = await api.menu(restaurant.id, token);
      setDishes(result.dishes);
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "Could not load menu.");
    }
  }

  async function addDish(dish: Dish) {
    try {
      await api.addToCart(dish.id, token);
      await refreshCart();
      setNotice(`${dish.name} added to your bag.`);
      setTimeout(() => setNotice(""), 2500);
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "Could not add item.");
    }
  }

  async function changeQuantity(dishId: string, quantity: number) {
    try {
      if (quantity <= 0) {
        await api.removeFromCart(dishId, token);
      } else {
        await api.updateCart(dishId, quantity, token);
      }
      await refreshCart();
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "Cart update failed.");
    }
  }

  async function sendMessageText(message: string) {
    if (!message || chatLoading || !token) return;

    setChatInput("");

    setMessages((previous) => [
      ...previous,
      { role: "user", content: message },
      { role: "assistant", content: "" },
    ]);

    setChatLoading(true);
    setToolActivity([]);

    let assistantText = "";

    try {
      await streamChat(message, token, sessionId, (eventName, data) => {
        if (eventName === "session") {
          setSessionId(data.session_id);
        }

        if (eventName === "tool_call") {
          setToolActivity((previous) => [
            ...previous,
            `Using ${data.tool.replaceAll("_", " ")}...`,
          ]);
        }

        if (eventName === "token") {
          assistantText += data.delta || "";

          setMessages((previous) => {
            const updated = [...previous];

            updated[updated.length - 1] = {
              role: "assistant",
              content: assistantText,
            };

            return updated;
          });
        }

        if (eventName === "cart_update" || eventName === "done") {
          refreshCart();
        }
      });
    } catch (error) {
      assistantText =
        error instanceof Error ? error.message : "Something went wrong.";

      setMessages((previous) => {
        const updated = [...previous];

        updated[updated.length - 1] = {
          role: "assistant",
          content: assistantText,
        };

        return updated;
      });
    } finally {
      setChatLoading(false);
    }
  }

  async function sendMessage(event: React.FormEvent) {
    event.preventDefault();
    await sendMessageText(chatInput.trim());
  }
  // }
  async function saveLocation() {
  const city = cityDraft.trim();

  if (!city || city.length < 2 || !token || !user) {
    return;
  }

  setLocationSaving(true);

  try {
    const updated = await api.updateProfile(
      { default_city: city },
      token
    );

    setUser(updated);

    const result = await api.restaurants(updated.default_city, token);

    setRestaurants(result);
    setSelectedRestaurant(null);
    setDishes([]);
    setShowLocation(false);

    setNotice(`Delivery location updated to ${updated.default_city}.`);

    setTimeout(() => setNotice(""), 3000);
  } catch (error) {
    setNotice(
      error instanceof Error
        ? error.message
        : "Could not update delivery location."
    );
  } finally {
    setLocationSaving(false);
  }
}
  function logout() {
    api.logout(token).catch(() => {});
    localStorage.removeItem("twiggy_token");
    setToken("");
    setUser(null);
    setRestaurants([]);
    setCart(null);
  }

  const filteredRestaurants = restaurants.filter((restaurant) => {
    const matchesSearch =
      restaurant.name.toLowerCase().includes(search.toLowerCase()) ||
      restaurant.cuisine.toLowerCase().includes(search.toLowerCase());

    const matchesCategory =
      activeCategory === "All" ||
      restaurant.cuisine.toLowerCase().includes(activeCategory.toLowerCase());

    return matchesSearch && matchesCategory;
  });

  if (loading) {
    return (
      <div className="loading-screen">
        <LoaderCircle className="spin" size={32} />
        <span>Preparing something delicious...</span>
      </div>
    );
  }

  if (!user) {
    return (
      <div className="auth-page">
        <div className="auth-visual">
          <div className="auth-brand">twiggy<span>.</span></div>
          <div className="auth-story">
            <span className="eyebrow">GOOD FOOD, SIMPLIFIED</span>
            <h1>Your next<br />favourite meal<br /><em>is a conversation.</em></h1>
            <p>Discover great food, ask Genie for recommendations, and order without the usual hassle.</p>
          </div>
          <div className="auth-footer">A little magic. A lot of flavour.</div>
        </div>

        <div className="auth-form-side">
          <div className="auth-form-wrap">
            <div className="mobile-brand">twiggy<span>.</span></div>
            <span className="eyebrow">WELCOME TO TWIGGY GENIE</span>
            <h2>{authMode === "register" ? "Let's get started." : "Welcome back."}</h2>
            <p className="muted">
              {authMode === "register"
                ? "Create your account and let the good food find you."
                : "Sign in to continue your food journey."}
            </p>

            <form onSubmit={handleAuth} className="auth-form">
              {authMode === "register" && (
                <>
                  <label>Your name
                    <input required minLength={2} placeholder="Your name"
                      value={authForm.name}
                      onChange={(e) => setAuthForm({ ...authForm, name: e.target.value })} />
                  </label>
                </>
              )}

              <label>Email address
                <input required type="email" placeholder="you@example.com"
                  value={authForm.email}
                  onChange={(e) => setAuthForm({ ...authForm, email: e.target.value })} />
              </label>

              <label>Password
                <input required type="password" minLength={8} placeholder="At least 8 characters"
                  value={authForm.password}
                  onChange={(e) => setAuthForm({ ...authForm, password: e.target.value })} />
              </label>

              {authMode === "register" && (
                <>
                  <div className="form-row">
                    <label>City
                      <input required value={authForm.city}
                        onChange={(e) => setAuthForm({ ...authForm, city: e.target.value })} />
                    </label>
                    <label>Food preference
                      <select value={authForm.diet}
                        onChange={(e) => setAuthForm({ ...authForm, diet: e.target.value })}>
                        <option value="veg">Vegetarian</option>
                        <option value="jain">Jain</option>
                        <option value="eggetarian">Eggetarian</option>
                        <option value="nonveg">Non-vegetarian</option>
                      </select>
                    </label>
                  </div>

                  <div className="form-row">
                    <label>Budget (₹)
                      <input type="number" min="1" max="50000" value={authForm.budget}
                        onChange={(e) => setAuthForm({ ...authForm, budget: Number(e.target.value) })} />
                    </label>
                    <label>Allergens
                      <input placeholder="e.g. peanut, dairy"
                        value={authForm.allergens}
                        onChange={(e) => setAuthForm({ ...authForm, allergens: e.target.value })} />
                    </label>
                  </div>
                </>
              )}

              {notice && <div className="error-message">{notice}</div>}

              <button className="primary-button auth-submit" type="submit">
                {authMode === "register" ? "Create account" : "Sign in"}
                <ArrowRight size={18} />
              </button>
            </form>

            <p className="auth-switch">
              {authMode === "register" ? "Already have an account?" : "New to Twiggy?"}
              <button onClick={() => {
                setAuthMode(authMode === "register" ? "login" : "register");
                setNotice("");
              }}>
                {authMode === "register" ? "Sign in" : "Create account"}
              </button>
            </p>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="app-shell">
      <header className="topbar">
        <a className="brand" href="#">twiggy<span>.</span></a>

        <button
  type="button"
  className="location location-button"
  onClick={() => {
    setCityDraft(user.default_city);
    setShowLocation(true);
  }}
  aria-label="Change delivery location"
>
  <MapPin size={16} />
  <div>
    <small>DELIVERING TO</small>
    <strong>{user.default_city}</strong>
  </div>
</button>

        <div className="topbar-actions">
          <button className="icon-button" onClick={() => setShowChat(true)} aria-label="Open Genie">
            <Sparkles size={19} />
            <span>Ask Genie</span>
          </button>
          <button className="cart-button" onClick={() => setShowCart(true)}>
            <ShoppingBag size={18} />
            <span>Your bag</span>
            {cart && cart.item_count > 0 && <b>{cart.item_count}</b>}
          </button>
          <button className="profile-button" onClick={logout} title="Sign out">
            <LogOut size={17} />
          </button>
        </div>
      </header>

      <main>
        <section className="hero">
          <div className="hero-copy">
            <span className="eyebrow"><Sparkles size={14} /> A NEW WAY TO ORDER</span>
            <h1>Cravings don't<br />wait. <em>Neither should you.</em></h1>
            <p>Tell Genie what you're in the mood for. Discover, customise and order your next great meal—all in one conversation.</p>
            <button className="primary-button" onClick={() => setShowChat(true)}>
              Chat with Genie <ArrowRight size={18} />
            </button>
            <div className="hero-note"><Check size={15} /> Your preferences. Your rules. Your food.</div>
          </div>

          <div className="hero-image">
            <img src="https://images.unsplash.com/photo-1547592180-85f173990554?auto=format&fit=crop&w=1200&q=90" alt="A table filled with delicious food" />
            <div className="image-caption">
              <span>MADE FOR YOUR CRAVINGS</span>
              <strong>Something wonderful<br />is on the menu.</strong>
            </div>
            <div className="floating-stamp"><Sparkles size={20} /><span>Good food<br />good mood</span></div>
          </div>
        </section>

        <section className="discovery-section">
          <div className="section-heading">
            <div>
              <span className="eyebrow">THE GOOD STUFF</span>
              <h2>Find your kind of <em>delicious.</em></h2>
              <p>Handpicked places to make your day a little tastier.</p>
            </div>
            <div className="restaurant-count">{filteredRestaurants.length} places to explore</div>
          </div>

          <div className="search-bar">
            <Search size={19} />
            <input value={search} onChange={(e) => setSearch(e.target.value)}
              placeholder="Search restaurants or cuisines..." />
            {search && <button onClick={() => setSearch("")}><X size={17} /></button>}
          </div>

          <div className="category-list">
            {["All", "Indian", "Biryani", "Chinese", "Desserts", "Pizza"].map((category) => (
              <button key={category}
                className={activeCategory === category ? "category active" : "category"}
                onClick={() => setActiveCategory(category)}>
                {category}
              </button>
            ))}
          </div>

          <div className="restaurant-grid">
            {filteredRestaurants.map((restaurant, index) => (
              <article className="restaurant-card" key={restaurant.id}
                onClick={() => openMenu(restaurant)}>
                <div className="restaurant-image">
                  <img src={foodImage(restaurant.cuisine)} alt={restaurant.name}
                    loading={index > 5 ? "lazy" : "eager"} />
                  <span className={restaurant.is_open ? "open-label" : "closed-label"}>
                    {restaurant.is_open ? "OPEN NOW" : "CLOSED"}
                  </span>
                </div>
                <div className="restaurant-info">
                  <div className="restaurant-title">
                    <h3>{restaurant.name}</h3>
                    <span className="rating"><Star size={13} fill="currentColor" /> {restaurant.rating.toFixed(1)}</span>
                  </div>
                  <p>{restaurant.cuisine} · {restaurant.city}</p>
                  <div className="restaurant-meta">
                    <span><Clock3 size={14} /> {restaurant.eta_minutes ?? "—"} min</span>
                    <span>₹{"₹".repeat(Math.max(1, restaurant.price_band))}</span>
                    <span className="view-menu">View menu <ArrowRight size={14} /></span>
                  </div>
                </div>
              </article>
            ))}
          </div>

          {filteredRestaurants.length === 0 && (
            <div className="empty-state">
              <Utensils size={32} />
              <h3>No restaurants found</h3>
              <p>Try another search or category.</p>
              <button className="text-button" onClick={() => { setSearch(""); setActiveCategory("All"); }}>Clear filters</button>
            </div>
          )}
        </section>

        <section className="genie-banner">
          <div className="genie-icon"><Sparkles size={26} /></div>
          <div>
            <span className="eyebrow">NOT SURE WHAT TO EAT?</span>
            <h2>Let Genie figure it out.</h2>
            <p>Try “Find me a spicy vegetarian dinner under ₹300.”</p>
          </div>
          <button className="light-button" onClick={() => setShowChat(true)}>
            Ask Genie <ArrowRight size={17} />
          </button>
        </section>
      </main>

      <footer className="footer">
        <a className="brand" href="#">twiggy<span>.</span></a>
        <p>Good food. Great company. One intelligent genie.</p>
        <span>© 2026 Twiggy Genie</span>
      </footer>

      {notice && user && (
        <div className="toast"><Check size={16} /> {notice}</div>
      )}

      {selectedRestaurant && (
        <div className="overlay" onClick={() => setSelectedRestaurant(null)}>
          <div className="menu-modal" onClick={(e) => e.stopPropagation()}>
            <button className="close-button" onClick={() => setSelectedRestaurant(null)}><X /></button>
            <div className="menu-cover">
              <img src={foodImage(selectedRestaurant.cuisine)} alt={selectedRestaurant.name} />
              <div>
                <span className="eyebrow">EXPLORE THE MENU</span>
                <h2>{selectedRestaurant.name}</h2>
                <p>{selectedRestaurant.cuisine} · {selectedRestaurant.city}</p>
              </div>
            </div>
            <div className="menu-content">
              <div className="menu-heading"><h3>What's cooking</h3><span>{dishes.length} dishes</span></div>
              {dishes.length === 0 ? (
                <div className="menu-loading"><LoaderCircle className="spin" /> Loading menu...</div>
              ) : dishes.map((dish) => (
                <div className="dish-row" key={dish.id}>
                  <div className="dish-details">
                    <span className={dish.veg_type === "veg" ? "veg-dot" : "nonveg-dot"} />
                    <h4>{dish.name}</h4>
                    <p>₹{dish.price.toFixed(0)} · {dish.prep_minutes} min prep</p>
                    <small>{dish.allergens.length ? `Contains: ${dish.allergens.join(", ")}` : "No listed allergens"}</small>
                  </div>
                  <button className="add-button" disabled={!dish.diet_compatible || !dish.allergen_safe || !selectedRestaurant.is_open}
                    onClick={() => addDish(dish)}>
                    <Plus size={16} /> ADD
                  </button>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
      {showLocation && (
        <div
          className="overlay"
          onClick={() => setShowLocation(false)}
        >
          <div
            className="location-modal"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="panel-heading">
              <div>
                <span className="eyebrow">DELIVERY PREFERENCES</span>
                <h2>Where should we deliver?</h2>
              </div>

              <button
                className="close-button"
                onClick={() => setShowLocation(false)}
              >
                <X />
              </button>
            </div>

            <p className="location-description">
              Choose your city to discover restaurants available near you.
            </p>

            <label className="location-label">
              Delivery city

              <input
                type="text"
                value={cityDraft}
                onChange={(e) => setCityDraft(e.target.value)}
                placeholder="Enter your city"
                maxLength={60}
              />
            </label>

            <button
              className="primary-button location-save-button"
              disabled={locationSaving || cityDraft.trim().length < 2}
              onClick={saveLocation}
            >
              {locationSaving ? (
                <>
                  <LoaderCircle className="spin" size={17} />
                  Updating location...
                </>
              ) : (
                <>
                  Save delivery location
                  <ArrowRight size={17} />
                </>
              )}
            </button>
          </div>
        </div>
      )}
      {showCart && (
        <div className="overlay" onClick={() => setShowCart(false)}>
          <aside className="side-panel" onClick={(e) => e.stopPropagation()}>
            <div className="panel-heading">
              <div><span className="eyebrow">YOUR ORDER</span><h2>Your bag</h2></div>
              <button className="close-button" onClick={() => setShowCart(false)}><X /></button>
            </div>

            {!cart?.items?.length ? (
              <div className="empty-state cart-empty">
                <ShoppingBag size={38} />
                <h3>Your bag is taking a break.</h3>
                <p>Find something delicious to bring it back to life.</p>
                <button className="primary-button" onClick={() => setShowCart(false)}>Explore food</button>
              </div>
            ) : (
              <>
                <p className="cart-restaurant"><ChefHat size={16} /> {cart.restaurant_name}</p>
                <div className="cart-items">
                  {cart.items.map((item) => (
                    <div className="cart-row" key={item.dish_id}>
                      <div><h4>{item.dish_name}</h4><p>₹{item.unit_price.toFixed(0)} each</p></div>
                      <div className="quantity-control">
                        <button onClick={() => changeQuantity(item.dish_id, item.quantity - 1)}><Minus size={13} /></button>
                        <span>{item.quantity}</span>
                        <button onClick={() => changeQuantity(item.dish_id, item.quantity + 1)}><Plus size={13} /></button>
                      </div>
                      <strong>₹{item.line_total.toFixed(0)}</strong>
                    </div>
                  ))}
                </div>
                <div className="cart-summary">
                  <div><span>Subtotal</span><strong>₹{cart.subtotal.toFixed(2)}</strong></div>
                  <div><span>Delivery</span><strong>₹{cart.delivery_fee.toFixed(2)}</strong></div>
                  <div><span>Taxes</span><strong>₹{cart.taxes.toFixed(2)}</strong></div>
                  <div className="cart-total"><span>Estimated total</span><strong>₹{cart.estimated_total.toFixed(2)}</strong></div>
                  {cart.eta_minutes && <p className="eta-note"><Clock3 size={15} /> Estimated delivery: {cart.eta_minutes} minutes</p>}
                  <button
  className="primary-button checkout-button"
  disabled={chatLoading}
  onClick={() => {
    setShowCart(false);
    setShowChat(true);

    void sendMessageText(
      "Please review my current cart. Check every item, quantity, subtotal, delivery fee, taxes, estimated total, delivery address and estimated delivery time. Present a clear order summary. Do not place the order. Ask me for confirmation before proceeding."
    );
  }}
>
  Review order with Genie <ArrowRight size={17} />
</button>
                  <p className="checkout-note">Your order will not be placed without your confirmation.</p>
                </div>
              </>
            )}
          </aside>
        </div>
      )}

      {showChat && (
        <div className="chat-window">
          <div className="chat-header">
            <div className="genie-avatar"><Sparkles size={20} /></div>
            <div><strong>Genie</strong><span><i /> Your food assistant</span></div>
            <button className="close-button" onClick={() => setShowChat(false)}><X /></button>
          </div>

          <div className="chat-messages">
            <div className="chat-day">YOUR CONVERSATION WITH GENIE</div>
            {messages.map((message, index) => (
              <div className={`chat-message ${message.role}`} key={index}>
                {message.role === "assistant" && <div className="mini-avatar"><Sparkles size={13} /></div>}
                <div className="message-bubble">
                  {message.content || (chatLoading && index === messages.length - 1
                    ? <span className="typing"><i /><i /><i /></span> : "")}
                </div>
              </div>
            ))}
            {toolActivity.length > 0 && chatLoading && (
              <div className="tool-activity">
                <Sparkles size={13} />
                <div>{toolActivity[toolActivity.length - 1]}</div>
              </div>
            )}
          </div>

          <div className="chat-suggestions">
            {["Find vegetarian food", "Dinner under ₹300", "Something spicy"].map((suggestion) => (
              <button key={suggestion} onClick={() => setChatInput(suggestion)}>{suggestion}</button>
            ))}
          </div>

          <form className="chat-input" onSubmit={sendMessage}>
            <input value={chatInput} onChange={(e) => setChatInput(e.target.value)}
              placeholder="Tell Genie what you're craving..." />
            <button type="submit" disabled={chatLoading || !chatInput.trim()}>
              {chatLoading ? <LoaderCircle className="spin" size={19} /> : <Send size={18} />}
            </button>
          </form>
          <p className="chat-disclaimer"><MessageCircle size={12} /> Genie will always ask before placing your order.</p>
        </div>
      )}
    </div>
  );
}

export default App;