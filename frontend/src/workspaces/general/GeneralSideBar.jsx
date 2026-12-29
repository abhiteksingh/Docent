import ChatList from '../../components/ChatList';

export default function GeneralSideBar(props) {
  return <ChatList workspace="general-workspace" word="chat" {...props} />;
}
