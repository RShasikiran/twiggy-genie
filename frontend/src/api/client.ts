const API_URL = "/api";

export interface User {
  id: string;
  name: string;
  email: string;
  diet: string;
  allergens: string[];
  default_city: string;
  default_budget: number;
}

export interface Restaurant {
  id: string;
  name: string;
  city: string;
  cuisine: string;
  description: string;
  rating: number;
  is_open: boolean;
  price_band: number;
  eta_minutes: number | null;
  distance_km: number | null;
}

export interface Dish {
  id: string;
  restaurant_id: string;
  name: string;
  veg_type: string;
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
  price: number;
  prep_minutes: number;
  rating: number;
  estimated_eta_minutes: number | null;
  diet_compatible: boolean;
  allergen_safe: boolean;
}

export interface CartItem {
  dish_id: string;
  dish_name: string;
  veg_type: string;
  quantity: number;
  unit_price: number;
  line_total: number;
  allergens: string[];
}

export interface Cart {
  id: string;
  version: number;
  restaurant_id: string | null;
  restaurant_name: string | null;
  items: CartItem[];
  item_count: number;
  subtotal: number;
  delivery_fee: number;
  taxes: number;
  estimated_total: number;
  eta_minutes: number | null;
}

export interface ChatMessage {
  role: "user" | "assistant";
  content: string;
}

async function request<T>(
  path: string,
  options: RequestInit = {},
  token?: string
): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...options.headers
    }
  });

  const data = await response.json().catch(() => ({}));

  if (!response.ok) {
    throw new Error(
      data.detail || data.message || `Request failed (${response.status})`
    );
  }

  return data as T;
}

export const api = {
  register: (payload: {
    name: string;
    email: string;
    password: string;
    diet: string;
    allergens: string[];
    default_city: string;
    default_budget: number;
  }) =>
    request<{
      access_token: string;
      user: User;
    }>("/auth/register", {
      method: "POST",
      body: JSON.stringify(payload)
    }),

  login: (email: string, password: string) =>
    request<{
      access_token: string;
      user: User;
    }>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password })
    }),

  me: (token: string) =>
    request<User>("/auth/me", {}, token),
  updateProfile: (
  payload: Partial<
    Pick<User, "name" | "diet" | "allergens" | "default_city" | "default_budget">
  >,
  token: string
) =>
  request<User>(
    "/profile",
    {
      method: "PUT",
      body: JSON.stringify(payload)
    },
    token
    ),

  logout: (token: string) =>
    request("/auth/logout", { method: "POST" }, token),

  restaurants: (city: string, token?: string) =>
    request<Restaurant[]>(
      `/restaurants?city=${encodeURIComponent(city)}&limit=50`,
      {},
      token
    ),

  menu: (restaurantId: string, token: string) =>
    request<{
      restaurant: Restaurant;
      dishes: Dish[];
      filtered_out_count: number;
    }>(`/restaurants/${restaurantId}/menu`, {}, token),

  cart: (token: string) =>
    request<Cart>("/cart", {}, token),

  addToCart: (dishId: string, token: string) =>
    request<Cart>(
      "/cart/items",
      {
        method: "POST",
        body: JSON.stringify({
          dish_id: dishId,
          quantity: 1,
          replace_cart: false
        })
      },
      token
    ),

  updateCart: (dishId: string, quantity: number, token: string) =>
    request<Cart>(
      `/cart/items/${dishId}`,
      {
        method: "PATCH",
        body: JSON.stringify({ quantity })
      },
      token
    ),

  removeFromCart: (dishId: string, token: string) =>
    request<Cart>(
      `/cart/items/${dishId}`,
      { method: "DELETE" },
      token
    )
};

export async function streamChat(
  message: string,
  token: string,
  sessionId: string | null,
  onEvent: (event: string, data: any) => void
) {
  const response = await fetch(`${API_URL}/chat/stream`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`
    },
    body: JSON.stringify({
      message,
      session_id: sessionId
    })
  });

  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(error.detail || "Unable to connect to Genie.");
  }

  if (!response.body) {
    throw new Error("Streaming is not supported by this browser.");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();

  let buffer = "";

  while (true) {
    const { value, done } = await reader.read();

    if (done) break;

    buffer += decoder.decode(value, { stream: true });

    const events = buffer.split("\n\n");
    buffer = events.pop() || "";

    for (const rawEvent of events) {
      const lines = rawEvent.split("\n");

      const eventName = lines
        .find(line => line.startsWith("event:"))
        ?.replace("event:", "")
        .trim();

      const dataLine = lines.find(line => line.startsWith("data:"));

      if (!eventName || !dataLine) continue;

      try {
        const data = JSON.parse(dataLine.replace("data:", "").trim());
        onEvent(eventName, data);
      } catch {
        console.warn("Could not parse chat event:", rawEvent);
      }
    }
  }
}