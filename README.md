# 🍔 Twiggy Genie
### AI-Powered Food Discovery & Ordering Assistant

Twiggy Genie is an AI-powered food discovery and ordering assistant designed to make food ordering easier, smarter, and more personalized.

Users can interact with Genie through a conversational interface to discover restaurants, explore menus, find dishes based on their preferences, manage their cart, and place orders through a confirmation-based ordering workflow.

The application combines an AI agent, backend commerce services, and a modern web interface to provide an integrated food-ordering experience.

---

## ✨ Key Features

### 🤖 AI-Powered Food Assistant
- Conversational food discovery and recommendations.
- Understands natural-language food requests.
- Helps users discover restaurants and suitable dishes.
- Supports contextual interactions during the ordering process.
- Includes a deterministic fallback when an external LLM provider is unavailable.

### 🍽️ Restaurant & Menu Discovery
- Restaurant discovery based on cuisine and location.
- Search for specific restaurants.
- Browse restaurant menus and dish details.
- Filter food according to dietary preferences.
- Supports allergen-aware food discovery.

### 🛒 Smart Cart & Ordering
- Add and remove food items.
- Update item quantities.
- Review cart contents.
- Calculate subtotal, delivery charges, taxes, and total amount.
- Preview orders before placement.
- Require explicit user confirmation before placing an order.

### 📦 Order Management
- Place confirmed orders.
- View order details.
- Track order status.
- Cancel orders when cancellation conditions are satisfied.
- Simulated order lifecycle and delivery updates.

### 🔐 Safety & Security
- User authentication.
- Password hashing.
- Authenticated API access.
- Allergen and dietary restrictions.
- Order confirmation safeguards.
- Environment-based configuration for sensitive credentials.

---

## 🧰 Technology Stack

| Component | Technologies |
|---|---|
| Frontend | React 19, TypeScript |
| Frontend Build Tool | Vite |
| UI Icons | Lucide React |
| Backend | Python, FastAPI |
| Database | SQLite, SQLAlchemy |
| Database Support | PostgreSQL |
| AI Integration | LLM API providers and deterministic fallback |
| Agent Communication | Model Context Protocol (MCP) |
| API Server | Uvicorn |
| Validation | Pydantic |
| Testing | Pytest |
| Version Control | Git and GitHub |

---

## 🏗️ Project Architecture

Twiggy Genie follows a frontend-backend architecture.

```text
                  USER
                   |
                   v
          REACT WEB INTERFACE
                   |
                   v
             FASTAPI BACKEND
                   |
          +--------+--------+
          |        |        |
          v        v        v
       AI AGENT  COMMERCE  AUTHENTICATION
          |      SERVICES
          |        |
          v        v
       MCP TOOLS  DATABASE
          |        |
          +--------+
                   |
                   v
             ORDER MANAGEMENT
                   |
                   v
           ORDER STATUS SIMULATOR
```

### Main Components

**1. Frontend**
- Provides the interactive chat interface.
- Displays restaurant and food information.
- Manages cart interactions.
- Shows order information and updates.

**2. Backend**
- Handles API requests.
- Manages authentication and user profiles.
- Processes restaurant and menu searches.
- Handles cart calculations and order operations.

**3. AI Agent**
- Interprets user requests.
- Coordinates food discovery and ordering operations.
- Uses available tools to retrieve application data.
- Supports deterministic fallback behaviour.

**4. MCP Server**
- Exposes application functionality through structured MCP tools.
- Enables the AI agent to interact with backend services.

**5. Database**
- Stores application data.
- Supports restaurant, menu, user, cart, and order operations.
- Uses SQLite for local development, with PostgreSQL support.

---

## 📂 Project Structure

```text
twiggy-genie/
│
├── backend/
│   ├── app/
│   │   ├── agent/
│   │   ├── api/
│   │   ├── core/
│   │   ├── db/
│   │   ├── mcp_server/
│   │   ├── models/
│   │   ├── schemas/
│   │   └── services/
│   │
│   ├── scripts/
│   ├── tests/
│   └── requirements.txt
│
├── frontend/
│   ├── src/
│   ├── public/
│   ├── package.json
│   └── vite.config.ts
│
├── data/
│   ├── restaurants.json
│   └── dishes.json
│
├── evals/
├── tests/
├── .env.example
├── .gitignore
└── README.md
```

---

## ⚙️ Installation & Setup

### Prerequisites

Install the following before running the project:

- Python 3.11 or later
- Node.js and npm
- Git

### 1. Clone the Repository

```bash
git clone https://github.com/RShasikiran/twiggy-genie.git
cd twiggy-genie
```

### 2. Configure Environment Variables

Create a `.env` file using the example configuration.

Windows PowerShell:

```powershell
Copy-Item .env.example .env
```

Update the required configuration values in `.env`.

**Important:** Never upload your actual `.env` file or API keys to GitHub.

### 3. Set Up the Backend

Navigate to the backend directory:

```powershell
cd backend
```

Create a virtual environment:

```powershell
python -m venv .venv
```

Activate it:

```powershell
.\.venv\Scripts\Activate.ps1
```

Install dependencies:

```powershell
pip install -r requirements.txt
```

Start the backend:

```powershell
uvicorn app.main:app --reload
```

The backend will be available at:

`http://127.0.0.1:8000`

API documentation:

`http://127.0.0.1:8000/docs`

### 4. Set Up the Frontend

Open another terminal and navigate to the frontend directory:

```powershell
cd frontend
```

Install dependencies:

```powershell
npm install
```

Start the development server:

```powershell
npm run dev
```

Vite will display the local frontend address in the terminal. Open that address in your browser.

### 5. Build the Frontend

To create a production frontend build:

```powershell
npm run build
```

---

## 🔑 AI Configuration

Twiggy Genie supports configurable AI providers.

The environment configuration includes options for:

- OpenAI-compatible APIs
- Google Gemini
- Anthropic Claude
- Deterministic fallback mode

Configure the required provider and API credentials in your `.env` file.

When an external LLM provider is not configured, the application can use its deterministic agent implementation for supported operations.

---

## 🛡️ Order Confirmation & Safety

Twiggy Genie follows a confirmation-based ordering process.

1. The user explores restaurants and menus.
2. The user adds food items to the cart.
3. Genie prepares an order preview.
4. The application calculates the complete order amount.
5. The user explicitly confirms the order.
6. The backend validates the confirmation and places the order.
7. The order status can subsequently be tracked.

An order must not be placed without the required user confirmation.

Dietary preferences, allergen restrictions, and order validation are also considered during the ordering process.

---

## 🧪 Testing

The project includes automated tests and evaluation components.

Run backend tests from the backend directory:

```powershell
python -m pytest
```

The tests help validate application functionality, including core services and ordering behaviour.

---

## 📊 Dataset

Twiggy Genie includes a sample restaurant and food catalogue containing:

- 120 restaurants
- 3,000 food items
- Multiple cuisine categories
- Restaurant and menu information

The catalogue supports restaurant discovery, food search, and menu exploration.

The included catalogue is sample application data, not a live restaurant inventory.

---

## ⚠️ Important Disclaimer

Twiggy Genie is a demonstration project.

Restaurant listings and menu information are based on the included sample dataset. Order processing, payment-related calculations, and delivery status updates are simulated.

The application does not currently connect to real restaurant ordering systems, payment gateways, or delivery partners. No real payment is processed and no food is dispatched.

Do not enter real payment credentials or sensitive personal information while using a demonstration deployment.

---

## 🚀 Future Improvements

Potential future enhancements include:

- Integration with real restaurant APIs.
- Payment gateway integration.
- Live delivery partner tracking.
- Voice-based food ordering.
- More advanced personalized recommendations.
- Improved analytics and user insights.
- Production deployment and monitoring.

---

## 👨‍💻 Developer

**Developed by:** R. Shasi Kiran

**Project:** Twiggy Genie

**GitHub Repository:**  
https://github.com/RShasikiran/twiggy-genie

---

⭐ If you find this project interesting, consider giving the repository a star!
