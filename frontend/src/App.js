import { useState, useEffect, useRef } from "react";
import axios from "axios";

function App() {
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const [questionId, setQuestionId] = useState(null);
  const [timeLeft, setTimeLeft] = useState(30);
  const [isTyping, setIsTyping] = useState(false);
  const [isListening, setIsListening] = useState(false);

  const chatEndRef = useRef(null);

  const TOKEN =
    "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJrdXNoYWxAZ21haWwuY29tIiwiZXhwIjoxNzc5NjgzNjQxfQ.zfEYMRSDNkr29dMJwK0r725592hs4U6hxenPmEE9ZDg";

  // 🔥 Auto Scroll
  useEffect(() => {
    chatEndRef.current?.scrollIntoView({
      behavior: "smooth",
    });
  }, [messages]);

  // ⏱ Timer Logic
  useEffect(() => {
    if (timeLeft <= 0) return;

    const timer = setTimeout(() => {
      setTimeLeft((prev) => prev - 1);
    }, 1000);

    return () => clearTimeout(timer);
  }, [timeLeft]);

  // 🔊 AI Voice Speaker
  const speakMessage = (text) => {
    window.speechSynthesis.cancel();

    const speech = new SpeechSynthesisUtterance(text);

    speech.lang = "en-US";
    speech.rate = 1;
    speech.pitch = 1;
    speech.volume = 1;

    const voices = window.speechSynthesis.getVoices();

    if (voices.length > 0) {
      speech.voice = voices[0];
    }

    window.speechSynthesis.speak(speech);
  };

  // 🚀 Start Interview
  const startInterview = async () => {
    try {
      setIsTyping(true);
      const res = await axios.post(
        "http://127.0.0.1:8000/interview/start",
        {
          role: "backend",
          company: "google",
          difficulty: "easy",
        },
        {
          headers: {
            Authorization: TOKEN,
          },
        }
      );

      setQuestionId(res.data.question_id);
      await new Promise((resolve) =>
        setTimeout(resolve, 1200)
      );
      setIsTyping(false);
      setMessages([
        {
          sender: "ai",
          text: res.data.question,
        },
      ]);

      setTimeLeft(30);

      // 🔊 Speak Question
      speakMessage(res.data.question);
    } catch (error) {
      setIsTyping(false);
      console.error(error);
      alert("Failed to start interview");
    }
  };

  // 📤 Send Message
  const sendMessage = async () => {
    if (!input.trim()) return;

    const userMessage = {
      sender: "user",
      text: input,
    };

    const newMessages = [...messages, userMessage];
    setMessages(newMessages);

    try {
      setIsTyping(true);
      const res = await axios.post(
        "http://127.0.0.1:8000/interview/answer",
        {
          question_id: questionId,
          answer: input,
        },
        {
          headers: {
            Authorization: TOKEN,
          },
        }
      );
      await new Promise((resolve) =>
  setTimeout(resolve, 1500)
      );
      // 🧠 Feedback
      const feedbackMessage = {
        sender: "ai",
        text: `Score: ${res.data.score}\n${res.data.feedback}`,
      };

      let updatedMessages = [...newMessages, feedbackMessage];

      // 🔊 Speak Feedback
      speakMessage(res.data.feedback);

      // 🔥 Follow Up
      if (res.data.follow_up) {
        updatedMessages.push({
          sender: "ai",
          text: res.data.follow_up,
        });
        setIsTyping(false);
        setMessages(updatedMessages);

        // 🔊 Speak Follow-up
        speakMessage(res.data.follow_up);

        setIsTyping(false);
        setInput("");
        return;
      }

            // 🔥 NEXT QUESTION 

      if (res.data.next_question) {

        updatedMessages.push({
          sender: "ai",
          text: res.data.next_question,
        });

        setQuestionId(res.data.next_question_id);

        // 🔊 Speak Next Question
        speakMessage(res.data.next_question);

        setTimeLeft(30);
      }

      // 🔥 INTERVIEW COMPLETED

      if (res.data.completed) {

        updatedMessages.push({
          sender: "ai",
          text: "🎉 Interview Completed!",
        });

        speakMessage("Interview Completed");
      }

      setMessages(updatedMessages);

      setInput("");
    } catch (error) {
       setIsTyping(false);
      console.error(error);
      alert("Failed to submit answer");
    }
  };

  // ⌨️ Enter Key
  const handleKeyPress = (e) => {
    if (e.key === "Enter") {
      sendMessage();
    }
  };

  // 🎤 Speech Recognition
  const startListening = () => {
    const SpeechRecognition =
      window.SpeechRecognition ||
      window.webkitSpeechRecognition;

    if (!SpeechRecognition) {
      alert("Speech Recognition not supported");
      return;
    }

    const recognition = new SpeechRecognition();

    recognition.lang = "en-US";
    recognition.continuous = false;
    recognition.interimResults = false;
    recognition.maxAlternatives = 1;

    console.log("🎤 Listening started...");
    setIsListening(true);
    recognition.start();

    // ✅ Voice Result
    recognition.onresult = (event) => {
      const transcript =
        event.results[0][0].transcript;

      console.log("✅ VOICE:", transcript);

      setInput(transcript);
    };

    // ❌ Errors
    recognition.onerror = (event) => {
      setIsListening(false);
      console.error(
        "❌ Speech error:",
        event.error
      );

      if (event.error === "not-allowed") {
        alert("Microphone permission denied");
      }
    };

    // 🎤 End
    recognition.onend = () => {

  console.log("🎤 Listening stopped");

  setIsListening(false);
   };
  };

  return (
  <div className="min-h-screen bg-[#0f0f0f] text-white p-5">

    {/* HEADER */}
    <div className="flex items-center justify-between mb-6">

      <h1 className="text-4xl font-bold flex items-center gap-3">
        🤖 AI Interview Chat
      </h1>

      <button
        onClick={startInterview}
        disabled={isTyping}
        className="bg-blue-600 hover:bg-blue-700 transition px-5 py-3 rounded-xl font-semibold disabled:bg-gray-700"
      >
        Start Interview
      </button>

    </div>

    {/* TIMER */}
    <div className="mb-4">
      <h2
        className={`text-2xl font-bold ${
          timeLeft <= 10
            ? "text-red-500"
            : "text-green-400"
        }`}
      >
        ⏱ Time Left: {timeLeft}s
      </h2>
    </div>

    {/* CHAT BOX */}
    <div
      className="
        mt-5
        h-[500px]
        overflow-y-auto
        bg-[#1a1a1a]
        border border-[#2b2b2b]
        rounded-2xl
        p-5
        shadow-2xl
      "
    >

      {messages.map((msg, index) => (

        <div
          key={index}
          className={`flex mb-5 ${
            msg.sender === "user"
              ? "justify-end"
              : "justify-start"
          }`}
        >

          <div
            className={`
              px-5
              py-3
              rounded-2xl
              max-w-[70%]
              text-lg
              leading-relaxed
              shadow-lg
              ${
                msg.sender === "user"
                  ? "bg-blue-600 text-white"
                  : "bg-[#2a2a2a] text-gray-100"
              }
            `}
          >
            {msg.text}
          </div>

        </div>

      ))}

      {/* TYPING */}
      {isTyping && (
        <div className="flex items-center gap-2 text-gray-400 italic mt-3 animate-pulse">
          🤖 AI is typing...
        </div>
      )}

      <div ref={chatEndRef} />

    </div>

    {/* INPUT AREA */}
    <div
      className="
        mt-5
        flex
        items-center
        gap-3
        bg-[#1a1a1a]
        border border-[#2b2b2b]
        rounded-2xl
        p-3
      "
    >

      <input
        type="text"
        value={input}
        onChange={(e) =>
          setInput(e.target.value)
        }
        onKeyDown={handleKeyPress}
        placeholder="Type your answer..."
        className="
          flex-1
          bg-transparent
          text-white
          outline-none
          text-lg
          px-3
        "
      />

      {/* SEND BUTTON */}
      <button
        onClick={sendMessage}
        disabled={isTyping}
        className="
          bg-blue-600
          hover:bg-blue-700
          transition
          px-5
          py-3
          rounded-xl
          font-semibold
          disabled:bg-gray-700
        "
      >
        Send
      </button>

      {/* MIC BUTTON */}
      <button
        onClick={startListening}
        className={`
          p-4
          rounded-full
          transition
          text-white
          ${
            isListening
              ? "bg-red-600 shadow-[0_0_25px_red]"
              : "bg-[#333]"
          }
        `}
      >
        🎤
      </button>

    </div>

  </div>
);
}

export default App;