import '../legal.css';

const UPDATED = '30 December 2026';

function Terms() {
  return (
    <>
      <h1>Terms of Service</h1>
      <p>Updated {UPDATED}. By using Docent, you agree to these terms.</p>

      <h2>What Docent does</h2>
      <p>You add files, and Docent answers questions about them, checks contracts, works with spreadsheets, makes study cards and helps you practise for interviews. It is a small, free service run by one person.</p>

      <h2>Check the answers</h2>
      <p>An AI writes the answers, and it can be wrong or miss something. Docent shows where an answer came from so you can check it. Don’t rely on it alone for anything important.</p>
      <p>Docent doesn’t give legal, financial or career advice. If a contract matters to you, ask a lawyer before you sign.</p>

      <h2>Your files</h2>
      <p>Your files stay yours. You let Docent store and process what is in them only to give you the service. Add only files you are allowed to use and share.</p>

      <h2>Please don’t</h2>
      <ul>
        <li>break the law, or use Docent to harm someone</li>
        <li>try to see other people’s files or chats</li>
        <li>overload the service, break it or get around its limits</li>
      </ul>
      <p>An account that does any of this can be closed.</p>

      <h2>No guarantees</h2>
      <p>Docent is provided as it is. It can be slow, unavailable or change, and it could stop one day. Keep your own copy of your files. As far as the law allows, the person who runs Docent isn’t responsible for losses that come from using it.</p>

      <h2>Changes and questions</h2>
      <p>If these terms change, the new version and its date will be on this page. For questions, use Contact on the <a href="/">home page</a>.</p>
    </>
  );
}

function Privacy() {
  return (
    <>
      <h1>Privacy Policy</h1>
      <p>Updated {UPDATED}. This is what Docent does with your information. It doesn’t sell it, show ads or use tracking tools.</p>

      <h2>What Docent saves</h2>
      <ul>
        <li><b>Your account.</b> Your email address, and your name and picture if you sign in with Google. If you use a password, it goes straight to Supabase, which handles sign-in.</li>
        <li><b>Your files.</b> The names, text and tables of the files you add. The original file isn’t kept.</li>
        <li><b>Your chats.</b> Your questions, the answers, and results such as study cards and pinned answers.</li>
        <li><b>Usage.</b> When your account used the AI and how much. This doesn’t include your words.</li>
      </ul>

      <h2>Who helps run it</h2>
      <p>Docent works with these companies:</p>
      <ul>
        <li><b>Groq</b> runs the AI. It gets what you type, such as questions, practice answers and job adverts, with recent messages from the chat. It also gets text from your files, both when you add them and when you ask about them. For a short file, that can be all of it. Groq says it doesn’t train AI on this. It normally doesn’t keep it either, but it may for up to 30 days to look into errors or misuse.</li>
        <li><b>Pinecone</b> stores the text of your files so it can be searched.</li>
        <li><b>Supabase</b> handles sign-in and stores your saved chats and results.</li>
        <li><b>Google</b> provides Google sign-in and the fonts on these pages, so it sees your internet address.</li>
        <li><b>Resend</b> emails what you send with the contact form to the person who runs Docent: your name, email address and message.</li>
        <li><b>The hosting companies</b> that keep Docent online may record visits, including internet addresses.</li>
      </ul>
      <p>These companies may work in other countries.</p>

      <h2>Who can see your files</h2>
      <p>Other users can’t. The person who runs Docent could open the database, but does so only to fix a problem, or if you ask for help or the law requires it. Please don’t add anything you couldn’t accept being seen in a security breach, such as passwords.</p>

      <h2>How long it is kept</h2>
      <p>Chats and files are kept until you delete them. Deleting a chat removes its messages, results and file text from Docent. Backups and the companies above may keep copies for a short time after that. Usage records and contact messages stay until you ask for them to be deleted.</p>

      <h2>Your browser</h2>
      <p>Docent keeps you signed in by storing a sign-in key in your browser. Signing out removes it.</p>

      <h2>Your choices</h2>
      <p>To delete your account, get a copy of your information or correct it, use Contact on the <a href="/">home page</a>. Write from the email address of your account.</p>

      <h2>Changes</h2>
      <p>If this policy changes, the new version and its date will be on this page.</p>
    </>
  );
}

export default function LegalPage({ page }) {
  return (
    <div className="legal">
      <header><a className="home" href="/">Docent</a><nav aria-label="Legal"><a href="/terms" aria-current={page === 'terms' ? 'page' : undefined}>Terms</a><a href="/privacy" aria-current={page === 'privacy' ? 'page' : undefined}>Privacy</a></nav></header>
      <main>{page === 'terms' ? <Terms /> : <Privacy />}</main>
    </div>
  );
}
