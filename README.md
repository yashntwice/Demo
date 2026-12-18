# FogSafe: Your Intelligent Fog Safety Companion
## Detailed Problem Description

Fog is a major weather-related hazard that significantly reduces visibility, making travelling dangerous, especially during winter.

During dense fog, drivers struggle to identify vehicles approaching from the front or travelling ahead, traffic signals and road signs, pedestrians crossing roads, dangerous curves and obstacles, road boundaries and lane marking and many other challenges. These challenges increase the risk of road accidents, vehicle collisions, traffic congestion and delays.

**The main problem is that people often lack accurate, location-specific, real-time information about fog conditions and the potential dangers ahead**.

Although traditional weather applications provide general weather forecasts, they may not provide sufficiently detailed information about visibility conditions on individual roads.

Our project aims to address this problem (particularly the roadways) using technology.

## Our Proposed Solution

FogSafe will be a web-based road travel assistance application powered by artificial intelligence, weather data and AWS cloud services.

It will help users:
✅ Check fog conditions before starting a journey.

✅ Identify potentially dangerous fog zones along their route.

✅ View current and predicted visibility conditions.

✅ Receive location-based safety notifications.

✅ Compare routes based on available fog information.

✅ Access practical safety recommendations during foggy weather.

** Our Main Idea **

Instead of simply telling users that fog exists, FogSafe will help them understand where fog may affect their journey, when conditions may worsen and what precautions they should consider.

### Five Main Features of FogSafe

This project has around five integrated modules.

#### 🌫️ Module 1: Real-Time Fog Monitoring
What does it do?

The application retrieves weather information from available APIs and monitoring sources.

We will monitor:

Atmospheric visibility

Temperature

Relative humidity

Wind speed

Weather 

Location

Observation time

Example

A user opens FogSafe in Delhi.

The dashboard displays:

Location: Delhi

Temperature:	8°C

Humidity:	96%

Visibility:	120 metres

Fog Risk:	Very High

Last Updated	06:30

Technical Implementation

Data flow:

Weather API → AWS Lambda → DynamoDB → FogSafe Dashboard

For the hackathon, we can integrate OpenWeather or Open-Meteo, subject to the availability and quality of visibility data.

#### 🛣️ Module 2: Smart Route Fog Detection

This should be our main innovative feature.

Suppose someone plans to travel from Delhi to Agra.

They enter:

Starting location: Delhi

Destination: Agra

FogSafe displays the route on a map.

It then analyses available weather information at multiple geographical points along the journey.

Example

Route Section	Estimated Fog Risk

Delhi:	Moderate

Faridabad:	High

Palwal:	Very High

Mathura:	High

Agra:	Low

These are hypothetical classifications for demonstration.

How will it work?

Step 1: The user enters a starting point and destination.

Step 2: A routing service generates the road route.

Step 3: The backend identifies sample points along the route.

Step 4: The system retrieves nearby visibility observations and forecasts.

Step 5: Our fog risk engine evaluates each sampled section.

Step 6: The map displays the estimated risk.

Visual Indicators

🟢 Low Risk

🟡 Moderate Risk

🟠 High Risk

🔴 Very High Risk

⚪ Insufficient Data

The last category is essential. We should not automatically label an area as safe just because no fog data is available.

Why is this innovative?

Most conventional navigation applications focus on:

Distance

Traffic

Travel time

Road closures

FogSafe adds weather-related visibility risk awareness to the journey-planning experience.

Route-level fog estimates will depend on the geographic coverage and accuracy of our weather sources.

#### 🔮 Module 3: AI-Based Fog Prediction

This module answers a particularly useful question:

"Will fog become more dangerous during my journey?"

Consider someone planning to travel at 5:00 am.

FogSafe analyses weather patterns and produces an estimated fog risk for the selected departure time.

Example Forecast

Location: Greater Noida

Time	Predicted Fog Risk

04:00	High

05:00	Very High

06:00	Very High

07:00	High

08:00	Moderate

09:00	Low

The user may decide to delay their journey after reviewing the forecast.

How will our AI model work?

Input Features
We can use:

Temperature

Humidity

Dew point

Wind speed

Recent visibility observations

Time of day

Historical weather patterns

Geographic location

Recommended Prediction Approach

For the MVP, start with two components.

Component A: Rule-Based Risk Engine

Uses observed visibility thresholds to classify current conditions.

For example:

Visibility	Prototype Risk Level

Above 1,000 m	Low

500–1,000 m	Moderate

200–500 m	High

Below 200 m	Very High

These thresholds are illustrative and should not be presented as official driving safety limits.

Component B: Machine Learning Model

After obtaining suitable training data, we can train a Random Forest model to predict fog occurrence or low-visibility risk.

Python libraries:

pandas

scikit-learn

NumPy

joblib

We need historical visibility labels to train and validate this model properly. Humidity alone is not enough to establish whether dense fog is occurring.

#### 🚨 Module 4: Intelligent Fog Alert System

This module helps drivers stay informed throughout their journey.

Alert Type 1: Pre-Journey Warning

Before starting a journey:

⚠️ Dense fog has been reported near Palwal. Visibility may be significantly reduced along your planned route.

Alert Type 2: Upcoming Fog Zone

While travelling:

🌫️ Warning: A low-visibility area has been identified approximately 5 km ahead. Reduce speed appropriately and maintain a safe following distance.

The distance shown must come from route geometry and reliable location data.

Alert Type 3: Weather Deterioration

⚠️ Visibility conditions are forecast to deteriorate along your route during the next hour.

Alert Type 4: Safer Departure Time

🕒 Forecast conditions may improve after 09:00. Consider delaying your journey if possible.

Driving Safety Considerations

Our alerts should be:

Short

Clearly prioritised

Delivered through voice when appropriate

Designed to minimise driver distraction

During active driving, the application should avoid requiring interaction with a screen.

AWS Implementation

We can use:

AWS Lambda for alert logic

Amazon SNS for supported notification delivery

Amazon DynamoDB for alert records

A web notification or audio interface for the demonstration

#### Module 5: Fog-Aware Journey Planning

This module combines all the previous features.

Imagine there are two possible routes.

Route A

Distance: 180 km

Expected duration: 3 hours

Fog risk: High

Route B

Distance: 205 km

Expected duration: 3 hours 35 minutes

Fog risk: Moderate

FogSafe would display both routes and their estimated fog exposure.

However, it should not automatically declare Route B safer.

Why?

Because overall road safety also depends on:

Road conditions

Traffic

Road closures

Lighting

Weather data accuracy

Visibility observations

For the hackathon, we should provide a route comparison and fog exposure advisory, allowing users to make informed decisions.

## FogGuard Rail backend

The implemented railway connection monitoring backend is in [fogguard-rail](fogguard-rail/README.md). See its [completion status](fogguard-rail/STATUS.md) for verification evidence and remaining checks.
