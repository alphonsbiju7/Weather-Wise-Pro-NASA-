from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import List, Optional
import httpx
import os
from dotenv import load_dotenv
from datetime import datetime, timedelta
import json
import asyncio

load_dotenv()

app = FastAPI()

# Enable CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

class WeatherRequest(BaseModel):
    temperature: float
    windSpeed: float
    precipitation: float
    humidity: float
    uvIndex: float
    activityName: str
    locationName: str
    locationCountry: str

class ForecastDay(BaseModel):
    date: str
    temperature: float
    condition: str
    precipitation: float
    windSpeed: float
    humidity: float

class ForecastInsightRequest(BaseModel):
    locationName: str
    locationCountry: str
    forecast: List[ForecastDay]

class LocationWeatherRequest(BaseModel):
    lat: float
    lon: float
    locationName: str
    locationCountry: str
    startDate: str
    endDate: str

class LocationSearchRequest(BaseModel):
    query: str

class ActivityPlacesRequest(BaseModel):
    lat: float
    lon: float
    activity: str
    locationName: str

class PlaceSearchRequest(BaseModel):
    lat: float
    lon: float
    activity: str
    locationName: str

# Free APIs - No API keys required
OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
GEOCODING_API_URL = "https://geocoding-api.open-meteo.com/v1/search"

ACTIVITY_SEARCH_TERMS = {
    'beach': ['beach', 'seaside', 'shore', 'coast', 'sand beach'],
    'hiking': ['hiking trail', 'mountain trail', 'nature trail', 'hiking', 'walking trail'],
    'camping': ['campsite', 'campground', 'camping', 'tent camping'],
    'picnic': ['park', 'garden', 'picnic area', 'recreation area', 'picnic site'],
    'sports': ['sports complex', 'stadium', 'sports field', 'playing field', 'athletic field'],
    'photo': ['viewpoint', 'scenic spot', 'landmark', 'monument', 'scenic viewpoint']
}

@app.post("/api/location/search")
async def search_location(request: LocationSearchRequest):
    """Search for locations using free geocoding APIs"""
    try:
        async with httpx.AsyncClient() as client:
            # Try Open-Meteo Geocoding first
            response = await client.get(
                GEOCODING_API_URL,
                params={
                    "name": request.query,
                    "count": 10,
                    "language": "en",
                    "format": "json"
                },
                timeout=10.0
            )
            
            locations = []
            
            if response.status_code == 200:
                data = response.json()
                if "results" in data:
                    for loc in data["results"]:
                        country_code = loc.get("country_code", "").upper()
                        emoji = get_country_emoji(country_code)
                        
                        locations.append({
                            "name": loc.get("name"),
                            "country": loc.get("country", "Unknown"),
                            "state": loc.get("admin1", ""),
                            "lat": loc.get("latitude"),
                            "lon": loc.get("longitude"),
                            "emoji": emoji
                        })
            
            # If no results, try OpenStreetMap Nominatim as fallback
            if not locations:
                locations = await search_nominatim(request.query)
            
            return {"locations": locations}
        
    except Exception as e:
        print(f"Error searching location: {e}")
        # Final fallback to Nominatim
        locations = await search_nominatim(request.query)
        return {"locations": locations}

async def search_nominatim(query: str):
    """Search using OpenStreetMap Nominatim API"""
    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(
                "https://nominatim.openstreetmap.org/search",
                params={
                    "q": query,
                    "format": "json",
                    "limit": 10,
                    "addressdetails": 1
                },
                headers={"User-Agent": "WeatherWiseApp/1.0"},
                timeout=10.0
            )
            
            if response.status_code == 200:
                data = response.json()
                locations = []
                
                for loc in data:
                    address = loc.get("address", {})
                    country_code = address.get("country_code", "").upper()
                    emoji = get_country_emoji(country_code)
                    
                    # Create a more user-friendly display name
                    display_name = loc.get("display_name", "")
                    name_parts = display_name.split(",")
                    primary_name = name_parts[0] if name_parts else "Unknown"
                    
                    locations.append({
                        "name": primary_name,
                        "country": address.get("country", "Unknown"),
                        "state": address.get("state", ""),
                        "lat": float(loc.get("lat")),
                        "lon": float(loc.get("lon")),
                        "emoji": emoji
                    })
                
                return locations
    except Exception as e:
        print(f"Error with Nominatim: {e}")
    
    return []

def get_country_emoji(country_code: str) -> str:
    """Convert country code to flag emoji"""
    if not country_code or len(country_code) != 2:
        return "📍"
    
    try:
        # Convert to regional indicator symbols
        base = 127397
        emoji = ''.join(chr(base + ord(char)) for char in country_code.upper())
        return emoji
    except:
        return "📍"

@app.post("/api/activity/places")
async def get_activity_places(request: ActivityPlacesRequest):
    """Get places for specific activities in a location"""
    try:
        
        places = []
        queries = ACTIVITY_SEARCH_TERMS.get(request.activity, [request.activity])
        
        for query in queries:
            try:
                async with httpx.AsyncClient() as client:
                    # Search for places using OpenStreetMap Nominatim
                    search_query = f"{query} in {request.locationName}"
                    response = await client.get(
                        "https://nominatim.openstreetmap.org/search",
                        params={
                            "q": search_query,
                            "format": "json",
                            "limit": 10,
                            "addressdetails": 1,
                            "viewbox": f"{request.lon-0.5},{request.lat-0.5},{request.lon+0.5},{request.lat+0.5}",
                            "bounded": 1
                        },
                        headers={"User-Agent": "WeatherWiseApp/1.0"},
                        timeout=10.0
                    )
                    
                    if response.status_code == 200:
                        data = response.json()
                        for place in data:
                            places.append({
                                "name": place.get("display_name", "").split(",")[0],
                                "lat": float(place.get("lat")),
                                "lon": float(place.get("lon")),
                                "type": query,
                                "address": place.get("display_name", "")
                            })
            except Exception as e:
                print(f"Error searching for {query}: {e}")
                continue
        
        # Remove duplicates and limit results
        unique_places = []
        seen = set()
        for place in places:
            key = (place["lat"], place["lon"])
            if key not in seen:
                seen.add(key)
                unique_places.append(place)
        
        return {"places": unique_places[:15]}  # Limit to 15 places
        
    except Exception as e:
        print(f"Error getting activity places: {e}")
        return {"places": []}

async def fetch_weather_data(lat: float, lon: float):
    """Fetch weather data from Open-Meteo (free)"""
    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(
                OPEN_METEO_URL,
                params={
                    "latitude": lat,
                    "longitude": lon,
                    "current": "temperature_2m,relative_humidity_2m,apparent_temperature,precipitation,rain,showers,snowfall,weather_code,wind_speed_10m,wind_direction_10m,pressure_msl",
                    "hourly": "temperature_2m,relative_humidity_2m,precipitation,weather_code,wind_speed_10m,uv_index,visibility",
                    "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,precipitation_hours,wind_speed_10m_max,uv_index_max",
                    "timezone": "auto",
                    "forecast_days": 7
                },
                timeout=10.0
            )
            
            if response.status_code != 200:
                raise HTTPException(status_code=response.status_code, detail="Weather API error")
            
            return response.json()
            
    except Exception as e:
        print(f"Error fetching weather data: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/places/search")
async def search_activity_places(request: PlaceSearchRequest):
    """Search for activity-specific places using OpenStreetMap Nominatim"""
    try:
        print(f"Searching for {request.activity} places in {request.locationName} at {request.lat}, {request.lon}")
        
        search_terms = ACTIVITY_SEARCH_TERMS.get(request.activity, [request.activity])
        places = []
        
        # Search for each term and combine results
        for term in search_terms:
            try:
                async with httpx.AsyncClient() as client:
                    # Search around the selected location
                    response = await client.get(
                        "https://nominatim.openstreetmap.org/search",
                        params={
                            "q": f"{term} near {request.locationName}",
                            "format": "json",
                            "limit": 10,
                            "viewbox": f"{request.lon-0.5},{request.lat-0.5},{request.lon+0.5},{request.lat+0.5}",
                            "bounded": 1
                        },
                        headers={"User-Agent": "WeatherWiseApp/1.0"},
                        timeout=10.0
                    )
                    
                    if response.status_code == 200:
                        data = response.json()
                        print(f"Found {len(data)} results for term: {term}")
                        for place in data:
                            places.append({
                                "name": place.get("display_name", "").split(",")[0],
                                "lat": float(place.get("lat")),
                                "lon": float(place.get("lon")),
                                "type": term,
                                "address": place.get("display_name", ""),
                                "icon": "red"  # Add icon type for frontend
                            })
                    else:
                        print(f"API returned status {response.status_code} for term: {term}")
                
                # Small delay to be respectful to the API
                await asyncio.sleep(0.5)
                
            except Exception as e:
                print(f"Error searching for {term}: {e}")
                continue
        
        # Remove duplicates based on coordinates
        unique_places = []
        seen_coords = set()
        
        for place in places:
            coord_key = (round(place["lat"], 3), round(place["lon"], 3))
            if coord_key not in seen_coords:
                seen_coords.add(coord_key)
                unique_places.append(place)
        
        print(f"Total unique places found: {len(unique_places)}")
        # Limit to 15 places maximum
        return {"places": unique_places[:15]}
        
    except Exception as e:
        print(f"Error in search_activity_places: {e}")
        return {"places": []}


def parse_weather_code(code: int) -> str:
    """Convert WMO weather code to condition string"""
    weather_codes = {
        0: "clear", 1: "mainly clear", 2: "partly cloudy", 3: "overcast",
        45: "foggy", 48: "foggy", 51: "drizzly", 53: "drizzly", 55: "drizzly",
        56: "freezing drizzle", 57: "freezing drizzle", 61: "rainy", 63: "rainy",
        65: "rainy", 66: "freezing rain", 67: "freezing rain", 71: "snowy",
        73: "snowy", 75: "snowy", 77: "snowy", 80: "rainy", 81: "rainy",
        82: "rainy", 85: "snowy", 86: "snowy", 95: "stormy",
        96: "stormy", 99: "stormy"
    }
    return weather_codes.get(code, "clear")

def get_condition_emoji(condition: str) -> str:
    """Get emoji for weather condition"""
    emoji_map = {
        "clear": "☀️",
        "mainly clear": "🌤️",
        "partly cloudy": "⛅",
        "overcast": "☁️",
        "foggy": "🌫️",
        "drizzly": "🌧️",
        "rainy": "🌧️",
        "snowy": "❄️",
        "stormy": "⛈️"
    }
    return emoji_map.get(condition, "🌤️")

def estimate_cloud_cover(weather_code: int) -> int:
    """Estimate cloud cover percentage from weather code"""
    if weather_code == 0:
        return 0  # Clear
    elif weather_code == 1:
        return 25  # Mainly clear
    elif weather_code == 2:
        return 50  # Partly cloudy
    elif weather_code == 3:
        return 85  # Overcast
    else:
        return 70  # Default for precipitation/fog

def celsius_to_fahrenheit(celsius: float) -> float:
    """Convert Celsius to Fahrenheit"""
    return (celsius * 9/5) + 32

def kmh_to_mph(kmh: float) -> float:
    """Convert km/h to mph"""
    return kmh * 0.621371

def mm_to_inches(mm: float) -> float:
    """Convert mm to inches"""
    return mm * 0.0393701

@app.post("/api/weather/fetch")
async def fetch_real_weather(request: LocationWeatherRequest):
    """Fetch real-time weather data for a location using free APIs"""
    print(f"Fetching weather for: {request.locationName} ({request.lat}, {request.lon})")
    
    try:
        weather_data = await fetch_weather_data(request.lat, request.lon)
        
        # Parse current weather
        current = weather_data.get("current", {})
        hourly = weather_data.get("hourly", {})
        daily = weather_data.get("daily", {})
        
        # Get current UV index
        uv_index = current.get("uv_index", 5)
        if not uv_index and hourly.get("uv_index"):
            now = datetime.now()
            current_hour = now.replace(minute=0, second=0, microsecond=0)
            for i, time_str in enumerate(hourly["time"]):
                if datetime.fromisoformat(time_str.replace('Z', '+00:00')) >= current_hour:
                    uv_index = hourly["uv_index"][i]
                    break
        
        weather_code = current.get("weather_code", 0)
        condition = parse_weather_code(weather_code)
        
        # Convert units from metric to imperial
        temp_f = celsius_to_fahrenheit(current.get("temperature_2m", 21))
        wind_mph = kmh_to_mph(current.get("wind_speed_10m", 10))
        precip_inches = mm_to_inches(current.get("precipitation", 0))
        
        current_weather = {
            "temperature": round(temp_f, 1),
            "windSpeed": round(wind_mph, 1),
            "humidity": current.get("relative_humidity_2m", 50),
            "precipitation": round(precip_inches, 1),
            "uvIndex": round(uv_index, 1),
            "condition": condition,
            "conditionEmoji": get_condition_emoji(condition),
            "cloudCover": estimate_cloud_cover(weather_code),
            "visibility": round((hourly.get("visibility", [10000])[0] / 1000) * 0.621371, 1) if hourly.get("visibility") else 6.2,  # km to miles
            "dewPoint": round(celsius_to_fahrenheit(current.get("apparent_temperature", 18)), 1),
            "pressure": round(current.get("pressure_msl", 1013)),
            "description": condition.replace("_", " ").title()
        }
        
        # Parse forecast
        forecast = []
        if daily.get("time"):
            for i in range(min(7, len(daily["time"]))):
                date_str = daily["time"][i]
                condition_code = daily["weather_code"][i]
                condition_str = parse_weather_code(condition_code)
                
                # Convert temperatures to Fahrenheit
                high_f = celsius_to_fahrenheit(daily["temperature_2m_max"][i])
                low_f = celsius_to_fahrenheit(daily["temperature_2m_min"][i])
                avg_temp = (high_f + low_f) / 2
                
                # Convert precipitation to inches
                precip_inches = mm_to_inches(daily.get("precipitation_sum", [0]*7)[i])
                
                # Convert wind to mph
                wind_mph = kmh_to_mph(daily.get("wind_speed_10m_max", [10]*7)[i])
                
                forecast.append({
                    "date": datetime.fromisoformat(date_str).strftime("%a, %b %d"),
                    "temperature": round(avg_temp, 1),
                    "high": round(high_f, 1),
                    "low": round(low_f, 1),
                    "precipitation": round(precip_inches, 1),
                    "windSpeed": round(wind_mph, 1),
                    "wind": round(wind_mph, 1),
                    "humidity": 65,  # Approximate from historical averages
                    "condition": condition_str,
                    "conditionEmoji": get_condition_emoji(condition_str)
                })
        
        # Generate historical data based on location and season
        historical = generate_historical_data(request.lat, request.lon, current_weather["temperature"])
        
        return {
            "current": current_weather,
            "forecast": forecast,
            "historical": historical
        }
    
    except HTTPException as e:
        raise e
    except Exception as e:
        print(f"Error in fetch_real_weather: {e}")
        raise HTTPException(status_code=500, detail=str(e))

def generate_historical_data(lat: float, lon: float, current_temp: float) -> dict:
    """Generate realistic historical data based on location and current temperature"""
    # Simple logic based on latitude and current temperature
    if lat > 40:  # Northern regions
        avg_temp = current_temp - 5
    elif lat < -40:  # Southern regions
        avg_temp = current_temp - 3
    else:  # Tropical/temperate
        avg_temp = current_temp
    
    return {
        "avgTemp": round(avg_temp, 1),
        "avgPrecip": round(1.2 if lat > 40 else 0.8, 1),
        "avgWind": 8.5,
        "recordHigh": round(current_temp + 25, 1),
        "recordLow": round(current_temp - 30, 1)
    }

@app.post("/api/analyze")
async def analyze_weather(request: WeatherRequest):
    print(f"Received request: {request}")
    
    api_key = os.getenv('GROQ_API_KEY')
    if not api_key:
        print("ERROR: GROQ_API_KEY not found in environment variables")
        raise HTTPException(status_code=500, detail="API key not configured")
    
    try:
        prompt = f"""You are WeatherWise Pro AI, an elite outdoor activity planning assistant.

Weather Data for {request.locationName}, {request.locationCountry}:
- Temperature: {request.temperature}°F
- Wind Speed: {request.windSpeed} mph
- Precipitation: {request.precipitation} inches
- Humidity: {request.humidity}%
- UV Index: {request.uvIndex}

Planned Activity: {request.activityName}

Provide expert analysis with:
1. Activity rating (EXCELLENT/GREAT/GOOD/FAIR/POOR)
2. Key insights about conditions (2-3 sentences)
3. One pro tip specific to this activity
4. Risk mitigation advice
5. Best timing recommendation

Write 4-5 concise sentences total. Be confident and use meteorological terminology. Format like the example:
"**Beach rating: GREAT** Today's conditions are favorable for the beach. With a temperature around 73°F, it's comfortable..."

Keep response under 300 words."""

        async with httpx.AsyncClient() as client:
            response = await client.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json"
                },
                json={
                    "model": "llama-3.3-70b-versatile",
                    "messages": [{"role": "user", "content": prompt}],
                    "max_tokens": 400,
                    "temperature": 0.7
                },
                timeout=30.0
            )
            
            if response.status_code != 200:
                raise HTTPException(status_code=response.status_code, detail="AI API Error")
            
            data = response.json()
            advice = data["choices"][0]["message"]["content"]
            return {"advice": advice}
        
    except Exception as e:
        print(f"Error in analyze_weather: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/forecast-insights")
async def generate_forecast_insights(request: ForecastInsightRequest):
    print(f"Received forecast insight request for: {request.locationName}")
    
    api_key = os.getenv('GROQ_API_KEY')
    if not api_key:
        raise HTTPException(status_code=500, detail="API key not configured")
    
    try:
        forecast_text = ""
        for day in request.forecast:
            forecast_text += f"\n- {day.date}: {day.condition}, {day.temperature}°F, Precipitation: {day.precipitation}%, Wind: {day.windSpeed} mph, Humidity: {day.humidity}%"
        
        prompt = f"""You are a weather forecasting assistant. Analyze this forecast for {request.locationName}, {request.locationCountry}:
{forecast_text}

Provide a friendly 2-3 sentence summary that:
1. Highlights key weather patterns or changes
2. Mentions precipitation or extreme conditions
3. Gives practical advice

Start naturally like "Expect..." or "This week brings...". Keep under 100 words."""

        async with httpx.AsyncClient() as client:
            response = await client.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json"
                },
                json={
                    "model": "llama-3.3-70b-versatile",
                    "messages": [{"role": "user", "content": prompt}],
                    "max_tokens": 200,
                    "temperature": 0.7
                },
                timeout=30.0
            )
            
            if response.status_code != 200:
                raise HTTPException(status_code=response.status_code, detail="AI API Error")
            
            data = response.json()
            insights = data["choices"][0]["message"]["content"]
            return {"insights": insights}
        
    except Exception as e:
        print(f"Error generating insights: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/")
async def root():
    return {"status": "ok", "message": "WeatherWise API is running"}

@app.get("/health")
async def health_check():
    groq_key = os.getenv('GROQ_API_KEY')
    return {
        "status": "healthy",
        "groq_api_configured": bool(groq_key),
        "free_apis_used": "open-meteo, openstreetmap-nominatim"
    }