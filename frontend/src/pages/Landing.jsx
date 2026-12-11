import { useState } from "react";
import { Link } from "react-router-dom";
import SoilScene from "../components/SoilScene.jsx";
import { Icon, ShareBar, useDocumentTitle } from "../components/ui.jsx";
import { useAuth } from "../context/AuthContext.jsx";

// Each example is the median reading for that crop in the model's reference
// data, and the confidence is what the live model returns for exactly these
// seven values. Nothing here is invented for the page.
const EXAMPLES = [
  {
    key: "rice",
    name: "Rice",
    confidence: 0.94,
    also: "Jute, 5%",
    readings: [
      ["N", "Nitrogen", "80"],
      ["P", "Phosphorus", "47"],
      ["K", "Potassium", "40"],
      ["pH", "Soil pH", "6.4"],
      ["Temp", "Temperature", "23.7 °C"],
      ["Humidity", "Humidity", "82%"],
      ["Rain a month", "Rainfall in an average month", "233 mm"],
    ],
  },
  {
    key: "maize",
    name: "Maize",
    confidence: 0.96,
    also: "Cotton, 1%",
    readings: [
      ["N", "Nitrogen", "76"],
      ["P", "Phosphorus", "48"],
      ["K", "Potassium", "20"],
      ["pH", "Soil pH", "6.3"],
      ["Temp", "Temperature", "22.8 °C"],
      ["Humidity", "Humidity", "65%"],
      ["Rain a month", "Rainfall in an average month", "84 mm"],
    ],
  },
  {
    key: "cotton",
    name: "Cotton",
    confidence: 0.97,
    also: "Maize, 1%",
    readings: [
      ["N", "Nitrogen", "117"],
      ["P", "Phosphorus", "46"],
      ["K", "Potassium", "19"],
      ["pH", "Soil pH", "6.8"],
      ["Temp", "Temperature", "24 °C"],
      ["Humidity", "Humidity", "80%"],
      ["Rain a month", "Rainfall in an average month", "80 mm"],
    ],
  },
];

const STEPS = [
  ["Enter your soil test", "Nitrogen, phosphorus, potassium and pH, as printed on your soil test report."],
  [
    "Add the climate",
    "Type your town to fill in temperature, humidity and rainfall from three years of weather records, or enter your own figures.",
  ],
  [
    "Read the result",
    "The best-matching crop, the runners-up, and a reading-by-reading comparison with what that crop needs.",
  ],
];

const INCLUDED = [
  ["A ranked recommendation", "The best match out of 22 crops, with up to three alternatives and their scores."],
  [
    "Confidence you can take at face value",
    "Model confidence says how strongly the model agrees with itself. It is never dressed up as a promise of yield.",
  ],
  [
    "A check on every reading",
    "Each value is set against the typical range for the crop, so you can see what fits and what does not.",
  ],
  [
    "Climate for your town",
    "Three-year averages of temperature, humidity and rainfall, looked up by place name. Every value is labelled with where it came from.",
  ],
  [
    "A second opinion from FAO data",
    "Temperature, soil pH and rainfall are checked against published crop limits. If the model picks something your readings cannot support, the result says so.",
  ],
  ["History and trends", "Every analysis is saved to your account, with charts of how your soil readings change."],
  [
    "Very little personal data",
    "An account needs a name, an email address and a password. No government ID, no phone number.",
  ],
];

const NOT_CONSIDERED = [
  "market prices, seed or labour availability, or your budget",
  "irrigation capacity, groundwater or soil texture",
  "pests, diseases or crop rotation history",
  "future weather or local regulations",
];

function ExampleReadout({ example }) {
  return (
    <div className="readout" aria-live="polite">
      <div className="readout__readings">
        <p className="readout__title">An example reading</p>
        <dl className="readout__grid">
          {example.readings.map(([short, full, value]) => (
            <div key={full}>
              <dt>
                <span aria-hidden="true">{short}</span>
                <span className="visually-hidden">{full}</span>
              </dt>
              <dd>{value}</dd>
            </div>
          ))}
        </dl>
      </div>
      <div className="readout__verdict">
        <p className="readout__title">What the model says</p>
        <div className="readout__result">
          <strong className="readout__crop">{example.name}</strong>
          <strong className="readout__percent">{Math.round(example.confidence * 100)}%</strong>
        </div>
        <ShareBar value={example.confidence} />
        <p className="readout__also">Model confidence. Also considered: {example.also}</p>
      </div>
    </div>
  );
}

export default function Landing() {
  useDocumentTitle(null);
  const { user } = useAuth();
  const [selected, setSelected] = useState("rice");
  const example = EXAMPLES.find((item) => item.key === selected);

  return (
    <>
      <section className="hero" aria-labelledby="hero-title">
        <div className="container hero__inner">
          <div className="hero__copy">
            <h1 id="hero-title">What should this soil grow?</h1>
            <p className="hero__lead">
              Enter seven readings from your soil test and local climate. You get the crop that fits best, how sure the
              model is, and which of your readings back it up.
            </p>
            <div className="cluster">
              <Link className="btn btn--lg btn--sun" to="/advisor">
                Analyze my soil
              </Link>
              <a className="btn btn--lg btn--ghost hero__secondary" href="#how-it-works">
                How it works
              </a>
            </div>
            <p className="hero__note">
              Free to use.{" "}
              {user ? null : "You will be asked to log in or create an account so your analyses can be saved."}
            </p>
          </div>

          <div className="hero__stage">
            <SoilScene
              crop={selected}
              className="hero__scene"
              layout="hero"
              label={`Animated illustration: a block of soil cut from a field, showing its layers, with young ${example.name.toLowerCase()} plants growing in rows on top. A storm passes over: rain blows across, the plants bend in the wind and lightning flashes now and then.`}
            />
            <div className="hero__panel">
              <div className="crop-switch" role="group" aria-label="Show an example for">
                {EXAMPLES.map((item) => (
                  <button
                    key={item.key}
                    type="button"
                    className="crop-switch__option"
                    aria-pressed={item.key === selected}
                    onClick={() => setSelected(item.key)}
                  >
                    {item.name}
                  </button>
                ))}
              </div>
              <ExampleReadout example={example} />
            </div>
          </div>
        </div>
        <div className="strata" aria-hidden="true">
          <span />
          <span />
          <span />
          <span />
        </div>
      </section>

      <section className="section" id="how-it-works" aria-labelledby="how-title">
        <div className="container">
          <div className="section__header">
            <h2 id="how-title">From soil report to recommendation in three steps</h2>
            <p>It takes about two minutes if you have a soil test report to hand.</p>
          </div>
          <ol className="steps">
            {STEPS.map(([title, text]) => (
              <li className="step" key={title}>
                <h3>{title}</h3>
                <p>{text}</p>
              </li>
            ))}
          </ol>
        </div>
      </section>

      <section className="section section--tint" aria-labelledby="features-title">
        <div className="container included">
          <div className="section__header">
            <h2 id="features-title">More than a crop name</h2>
            <p>
              Every analysis is laid out so you can see what the model said, what is a simple rule, and what you could
              change.
            </p>
          </div>
          <dl className="included__list">
            {INCLUDED.map(([title, text]) => (
              <div className="included__item" key={title}>
                <dt>{title}</dt>
                <dd>{text}</dd>
              </div>
            ))}
          </dl>
        </div>
      </section>

      <section className="section" aria-labelledby="why-title">
        <div className="container split">
          <div>
            <h2 id="why-title">Built to be understood, not just believed</h2>
            <ul className="checklist">
              <li>
                <Icon name="check-circle" />
                <span>
                  <strong>Two kinds of result, clearly separated.</strong> The crop recommendation comes from a
                  machine-learning model. The reading comparison is a plain rule. Each is labelled.
                </span>
              </li>
              <li>
                <Icon name="check-circle" />
                <span>
                  <strong>Warnings when the model is guessing.</strong> If your readings are unlike anything the model
                  was trained on, the result says so instead of hiding it.
                </span>
              </li>
              <li>
                <Icon name="check-circle" />
                <span>
                  <strong>Works on a phone.</strong> Every page is designed for small screens and keyboard or
                  screen-reader use.
                </span>
              </li>
            </ul>
          </div>
          <div className="limits" id="limitations">
            <h3 className="limits__title">What this tool cannot tell you</h3>
            <p>The model sees only seven numbers. It does not know about:</p>
            <ul className="checklist checklist--neutral">
              {NOT_CONSIDERED.map((item) => (
                <li key={item}>
                  <Icon name="x" />
                  <span>{item}</span>
                </li>
              ))}
            </ul>
            <p className="small">
              Use the recommendation as one input to your decision and confirm it with a local agronomist or
              agricultural extension officer.
            </p>
          </div>
        </div>
      </section>

      <section className="cta-band" aria-labelledby="cta-title">
        <div className="container cta-band__inner">
          <div>
            <h2 id="cta-title">Have your soil test to hand?</h2>
            <p>Enter the values and get a recommendation in a couple of minutes.</p>
          </div>
          <Link className="btn btn--lg btn--sun" to="/advisor">
            Analyze my soil
          </Link>
        </div>
      </section>
    </>
  );
}
